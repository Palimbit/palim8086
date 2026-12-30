# Integration contract

## Composition and clocks

The files in `rtl/native.f` form `palim8086_minimal` (`palim8086_eu_compact.sv`
is needed only with `COMPACT_EXECUTION_UNIT=1`); `rtl/all.f` includes
the digital 8284/8288 and maximum-mode/pin front ends. Preserve one definition
per module. The minimal top takes one logical CPU clock. It does not create or
assume the parent's service, SDRAM or pixel clocks. Cross an entire transaction,
including data and response, when the parent uses a different domain.

`reset` is synchronous and active high. Reset starts at CS:IP = FFFF:0000.
Deterministic FPGA reset values for otherwise undefined registers do not claim
NMOS power-up state. Supply synchronous `intr`, `nmi`, `test_busy` and `bus_hold`
to the logical top; physical pins require the separate input front end or the
parent's CDC policy. NMI is edge-sensitive; INTR follows IF and interrupt shadows.
WAIT observes TEST. ESC/WAIT are interfaces, not an 8087 arithmetic implementation.

## Logical bus

| Signal | Contract |
| --- | --- |
| `bus_valid` | Current external cycle is active in T1/T2/T3/Tw; T4 is its tail |
| `bus_kind[2:0]` | 0 CODE, 1 memory read, 2 memory write, 3 I/O read, 4 I/O write, 5 INTA |
| `bus_address[19:0]` | Physical byte address; I/O cycles use the 16-bit I/O space |
| `bus_lanes[1:0]` | Bit0 D7:0/even byte bank; bit1 D15:8/odd byte bank |
| `bus_data[15:0]` | Write data in its physical lane |
| `bus_complete` | Completion sampled in T3 or Tw; do not acknowledge one operation twice |
| `bus_read_data[15:0]` | Valid read data in its physical lane at completion |
| `bus_cancel` | Reset cancellation; **not** a redirect-cancel request |
| `phase[2:0]` | 0 idle, 1 T1, 2 T2, 3 T3, 4 Tw, 5 T4 |

A maintained valid level is one bus cycle, not a request to repeat I/O side
effects on every service tick. The parent captures the request, performs one
effect and completes it only with valid data. An even word uses both lanes;
an odd word is split into two cycles. The parent owns the global RAM/ROM/video
map and crossing of device boundaries. Do not move odd-bank read data to D7:0.

A code redirect flushes queued bytes and poisons an already issued fetch; the
fetch drains through its bus cycle and cannot revive stale code. It does not
cancel completed operand effects. `launch_valid/launch_kind` expose an upcoming
launch for qualified parent adapters; they are not an additional accepted cycle.
`bus_lock/bus_atomic` protect their corresponding sequences. Do not grant DMA
between the two INTA cycles. `bus_hold` stops new cycles and lets the one in
progress finish. Do not raise it while `bus_atomic` is 1: the 8086 grants no
bus request between the two cycles of a word at an odd address. If it is
raised there, the second cycle runs when `bus_hold` falls; the first is not
repeated. `bus_segment_status` carries the selected segment
status for the maximum-mode wrapper.

## Execution and verification

`prefetch_enable` permits filling the six-byte queue. `run` selects continuous
execution; `start` starts a stopped test operation. `state_load` with
`load_ready` is a verification interface accepted only with CPU/bus idle. It is
not a BIOS loader. A production host installs ROM through its memory system
and resets the CPU.

`initial_state` and `architectural_state` contain fourteen 16-bit registers:
AX, CX, DX, BX, SP, BP, SI, DI, ES, CS, SS, DS, IP, FLAGS.
`retired` marks completion; `unsupported/unsupported_opcode` must be checked
when diagnosing a stop. Queue contents, EU state, redirect and address outputs
are observers, not replacement sources for satisfying memory reads.

The BRANCH_FILL regression checks the interrupt boundary after a taken branch
following STI, before decoding CLI at the target. It also checks saved IP/IF,
one interrupt and two acknowledgements. See docs/release-review.md.

## Digital pin front end

`palim8086_maximum` exposes separate values/output enables for AD, high
address/BHE, status and LOCK, open-drain RQ/GT indications and registered QS.
Resolve tri-state pins at the board top; do not connect opposing drivers.
The 8288 model covers the digital system-bus profile; IOB/MCE/PDEN variants
are not implemented.

`palim8284` and `palim8288` model the chips' pins; they are not clock sources
for other logic. The CLK and PCLK of `palim8284` are registers clocked by EFI.
A design that builds `palim8086_isolated` clocks the CPU with that CLK and has
to declare it in its timing constraints as a clock generated from EFI, with
edges 1, 3 and 7. READY and RESET change on its falling edge, so the paths
from and to them have a third or two thirds of the CLK period. ALE of
`palim8288` is combinational with CLK: sample it or use it as an enable, not
as a clock. New logic belongs in the parent's own clock domain.

`palim8086_isolated` adds EFI3x clock division, a one-third-duty CLK, PCLK,
reset and digital READY/input synchronization. Two-stage synchronizers are
an FPGA integration policy; analog setup/hold apertures and metastability are
outside this contract. NMI must span at least two CLK periods in this front end.
The lab services RAM/I/O from ALE/AD/BHE/8288 pins, not from internal data probes.

### READY_PRE_SYNCHRONIZED

`palim8086_maximum` and `palim8086_isolated` take the parameter
`READY_PRE_SYNCHRONIZED`. With the default, 0, READY is latched on the falling
edge of CLK before it is used. Set it to 1 only when the parent's READY

- already belongs to the CPU clock domain,
- changes only on the falling edge of CLK, and
- stays stable through the low phase up to the next rising edge.

The READY output of `palim8284` meets these conditions. The CPU then uses
READY directly, without the extra latch. An asynchronous READY, or one that
moves during the low phase, must keep the default. The two settings are not
cycle-equivalent: with a READY that changes on the falling edge, the default
latch is expected to see each change one CPU clock later, although that
difference has not been measured as a wait-state count. In this repository
the value 1 is linted but not simulated; the PC2086 core qualified it in its
own test bench.

### ready_direct

`palim8086_maximum` and `palim8086_isolated` also have the input
`ready_direct`. While it is high the CPU uses READY directly, as with
`READY_PRE_SYNCHRONIZED=1`, but only for the transfers the parent chooses; the
parent may change it from one transfer to the next. The same three conditions
apply to READY whenever `ready_direct` is high. Tie it to 0 when unused.

It is meant for a parent that knows some targets answer early, for example
its own RAM, and wants to save the latch clock on those transfers only. The
parent decides from `bus_kind` and `bus_address`; the CPU has no knowledge of
any machine's memory map. `sim/cpu_maximum_test.cpp` checks that a READY
rising after the falling edge completes the transfer in the same clock with
`ready_direct`, one clock or the programmed waits earlier than the latched
path, and that a READY stable before the falling edge takes the same number
of clocks on both paths.

### COMPACT_EXECUTION_UNIT

The three CPU tops take the parameter `COMPACT_EXECUTION_UNIT`. With the
default, 0, `palim8086_minimal` builds `palim8086_eu`; with 1 it builds
`palim8086_eu_compact`, the same execution unit in less logic. Results, bus
cycles and the number of clocks are the same from the first reset on, and
`eu_state` reports the same codes. It is an implementation choice for a core
that is short of logic, not a variant of the CPU.
[compact-execution-unit.md](compact-execution-unit.md) lists what differs,
how the two are compared and what the option saves.

### Reset recovery

`palim8086_inputs` holds `core_reset` for `RECOVERY_CLOCKS` clocks after the
reset pin is released, using a 4-bit counter, so the budget must be 1 to 15.
The registered `recovery_active` flag that drives `core_reset` is derived
from that 4-bit count; widening the counter means updating the flag too.

The JSON contracts under `verification/8086/` provide detailed signal and
instruction selections. Manufacturer documentation, digital simulation,
complete-core timing and physical silicon observations are separate evidence.
