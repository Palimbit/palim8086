# Compact execution unit

`COMPACT_EXECUTION_UNIT` is a parameter of `palim8086_minimal`.
`palim8086_maximum` and `palim8086_isolated` pass it on. It chooses which of
two implementations of the execution unit is built:

| Value | Module | File |
| --- | --- | --- |
| 0, the default | `palim8086_eu` | `rtl/cpu/palim8086_eu.sv` |
| 1 | `palim8086_eu_compact` | `rtl/cpu/palim8086_eu_compact.sv` |

Both execute the same instructions with the same results, the same bus
cycles and the same number of clocks. The compact unit needs less logic. Set
the parameter to 1 in a core that is short of logic elements; leave it alone
otherwise. It is not a machine variant and it does not trade function or
timing for area.

```systemverilog
palim8086_isolated #(.COMPACT_EXECUTION_UNIT(1)) cpu ( ... );
```

## What it trades

Combinational logic for registers: the one-hot state adds 60 flip-flops and
the nine rewrites remove about 2,150 combinational cells on a Cyclone IV.
Figures from Quartus Prime Lite 21.1 with the unit as it is since
2026-11-26, the CPU instantiated as `palim8086_isolated` with the outputs a
core does not use left open:

| Measurement | Standard | Compact |
| --- | --- | --- |
| The CPU after synthesis for an EP4CE22F17C8, combinational cells / registers | 8,059 / 1,066 | 5,902 / 1,126 |
| The same in a fitted test design (the CPU between registers), logic elements of the design over ten fitter seeds | 8,215 to 8,234 | 6,075 to 6,098 |
| The CPU after synthesis for a 5CSEBA6U23I7, combinational ALUTs / registers | 5,179 / 1,065 | 4,236 / 1,126 |

The compact unit as it was first released (2026-11-21, five rewrites) took
6,444 / 1,163 in the first row and 5,192 / 1,164 in the third. With it the
PC2086 core fitted the SiDi (22,320 logic elements), which it did not with
the standard unit (23,716 combinational nodes); on the Cyclone V of the
MiSTer that core took about 200 ALMs more with it than with the standard
unit. The third row says that this has changed after synthesis; no Cyclone V
design has been fitted with the present unit.

A core that sets it to 1 has to compile `palim8086_eu_compact.sv` as well;
`rtl/native.f`, `rtl/all.f` and `component.json` list it. Synthesis
assignments made by entity name, such as `-entity palim8086_eu` in a Quartus
project, do not reach the compact unit: repeat them for
`palim8086_eu_compact`.

## Timing

These are fits and static timing, not simulation, and of a test design, not
of a core. The design holds the CPU, instantiated as above, between
registers of a 48 MHz clock; the CPU clock is 8 MHz, made by the clock
generator of `palim8086_isolated` from that clock divided by two. Its
tightest paths leave the CPU clock for the 48 MHz one (20.833 ns): from the
state of the execution unit through the bus interface to the bus outputs.
The table gives the worst setup slack of those paths on an EP4CE22F17C8,
one fit for each seed:

| Execution unit | Seeds | Mean | Lowest | Highest |
| --- | --- | --- | --- | --- |
| Standard | 10 | +3.97 ns | +3.01 ns | +4.91 ns |
| Compact | 10 | +3.87 ns | +2.90 ns | +5.21 ns |
| Compact as first released (2026-11-21) | 8 | +2.25 ns | +1.77 ns | +2.76 ns |

The first compact unit compared its 81-bit state as a whole and was about
1.7 ns slower than the standard unit on these paths. Since each state is
tested by its own bit the two are level: the spread between seeds, about
0.7 ns, is larger than their difference.

The standard unit was left as it is because of the same paths. Four of the
rewrites (2, 7, 8 and 9 in the list below) apply to it as well and were
tried there in three combinations. They save 81 to 132 of its 8,059 cells,
and with them the mean of ten seeds was between +3.03 and +3.72 ns where it
is +3.97 ns, on paths of the same kind and depth. Only the largest of those
differences is clear of the spread, but a core that uses the standard unit
keeps exactly the logic it had, and a core that needs the area sets the
parameter.

None of this predicts the margin of a core, which depends on what the CPU
is connected to and on how full the device is.
`verification/area-reduction-20261126.json` has every seed.

## What a core that does not use it sees

Nothing changes in `palim8086_eu.sv`: the file is byte for byte the one
before the option existed, and its hash in the maintenance records is the
same. That still holds after the area work of 2026-11-26, which is all in
the compact unit ("Timing" above says why). `palim8086_minimal` selects the
unit in a generate block, so the instance path of the execution unit is
`standard.eu` (or `compact.eu`) where it was `eu`. A core that names that
path, in a constraint or a test bench, has to follow it.

## What is different in the compact unit

Nine rewrites, each of which leaves every result and every clock as it is:

1. **One-hot state.** The state is 81 bits, one per state, in place of an
   8-bit code, and a state is tested by its own bit. The two registers that
   hold a state to return to are one-hot too. `debug_state` (the `eu_state`
   output) still gives the binary codes.
2. **One register for the state and for the state after a wait.** The
   standard unit has a register for the state, which holds MICRO_WAIT during
   a wait, and a second one for the state that the wait leads to. In the
   compact unit one register holds that state from the moment the wait is
   entered, and a flag marks the wait. The state it reports is still
   MICRO_WAIT while the flag is set.
3. **Two register write ports.** Wherever an instruction writes a register it
   chooses itself, the standard unit has its own write. The compact unit
   collects them in two ports (address, data, byte enables) that are applied
   once, after the state case. The second port, used by XCHG, has priority on
   the same byte; both have priority on the writes to fixed registers
   (XCHG AX,r and POP r, including POP SP). That is the order the separate
   writes have in the standard unit. A write of one byte carries its value in
   the low byte of the port data, whichever byte of the register it goes to,
   so a result reaches the port in one form.
4. **Six-bit wait counter** in place of ten bits. The longest wait any
   instruction asks for is 62 clocks (AAD: 54 plus one per set bit of its
   byte), so six bits lose nothing.
5. **One adder/subtractor for DAA, DAS, AAA and AAS.** The correction (06h,
   60h or 66h) is selected first and added or subtracted once, where the
   standard unit has two conditional steps.
6. **One subtraction in the division step.** The same 16-bit subtraction
   gives the quotient bit and the remainder, where the standard unit has a
   comparator and a subtractor.
7. **One negation each for the quotient and the remainder** of a signed
   division. The standard unit negates them as 16-bit values for the word
   form and again as 8-bit values for the byte form; the low byte of the
   16-bit negation is the 8-bit one.
8. **One negation of the accumulator and one of the operand** for the signed
   forms of MUL and DIV and for NEG. The standard unit negates DX:AX, AX and
   AL separately, and the operand at four places; the low bits of a negation
   depend only on the low bits of the value, so the narrower forms take the
   low word or byte of the wide one.
9. **One adder for the target of a relative jump or call.** The standard unit
   adds an 8-bit displacement at one place and a 16-bit one at another; the
   compact unit selects the displacement by the state and adds once.

Rewrites 2 and 7 to 9, and the single-bit state tests and the byte form of
the write ports, were added on 2026-11-26.

Everything else is the standard unit, including the BRANCH_FILL interrupt
boundary and the suspension of prefetching after a taken conditional jump.

### Before the first reset

Neither unit has a defined state until it has been reset, and the CPU must
be reset before use, as before. The two are not the same in that interval:
registers that power up at zero put the standard unit in its STOP state and
the compact unit in no state at all, from which it would report
`unsupported` and wait for reset. From the first reset on they agree.

## The compact file is generated

`palim8086_eu_compact.sv` is not written by hand. `tools/compact_eu.py`
derives it from `palim8086_eu.sv`, so a correction to the execution unit is
made once and reaches both:

```sh
python tools/compact_eu.py           # check: the committed file is the derived one
python tools/compact_eu.py --write   # regenerate after changing palim8086_eu.sv
```

Each substitution states how many times it must apply. If `palim8086_eu.sv`
changes in a way the tool does not recognise (a new state, a new register
write, a wait constant that does not fit) the tool stops instead of writing a
different unit. The check is also one of the unit tests.

## How the two are compared

The runners that build a CPU top take `--execution-unit`:

```sh
python tools/run_cpu_eu.py --output build/eu-compact --corpus /path/to/v1 --opcodes 00,29,33,74,A1,A4 --latencies 0,1,7 --limit 2000 --execution-unit compact
python tools/run_cpu_eu.py --output build/eu-lockstep --corpus /path/to/v1 --opcodes 00,29,33,74,A1,A4 --latencies 0,1,7 --limit 2000 --execution-unit lockstep
python tools/run_cpu_isolated.py --output build/isolated-lockstep --execution-unit lockstep
python tools/run_cpu_maximum.py --output build/maximum-lockstep --execution-unit lockstep
python tools/run_cpu_eu.py --output build/eu-control --corpus /path/to/v1 --execution-unit lockstep-control
```

`compact` builds the top with the parameter set, and every test that runs on
the resulting executable tests the compact unit. `lockstep` builds a wrapper
with the ports of the top that holds both versions, gives them the same
inputs and compares all their outputs on every clock edge from the first
reset on; the simulation stops at the first difference. The test bench does
not know the difference, so every test it runs is also a comparison of the
two units clock by clock. `lockstep-control` builds a compact unit whose
waits last one clock too long and passes only if the lockstep run stops.

`tools/check_lint.py` lints the three CPU tops with the parameter at 0 and
at 1.

## Comparing with an earlier revision

A change that must not alter any result or clock, in either unit, is
compared with the CPU as it was before the change. The same runners take
`--reference DIR`, where `DIR` is a checkout of the earlier revision (for
example from `git worktree add ../reference <revision>`) or its `rtl/cpu`
folder:

```sh
python tools/run_cpu_eu.py --output build/eu-reference --corpus /path/to/v1 --opcodes 00,29,33,74,A1,A4 --latencies 0,1,7 --limit 2000 --reference ../reference
python tools/run_cpu_eu.py --output build/eu-reference-compact --corpus /path/to/v1 --execution-unit compact --reference ../reference
python tools/run_cpu_isolated.py --output build/isolated-reference --reference ../reference
python tools/run_cpu_maximum.py --output build/maximum-reference --reference ../reference
python tools/run_cpu_eu.py --output build/eu-reference-control --corpus /path/to/v1 --reference ../reference --reference-control
```

The wrapper holds the top of this tree, with the unit that
`--execution-unit` names, and the top of the earlier revision with its
standard unit, its modules renamed. Both receive the same inputs and all
their outputs are compared on both edges of every clock, from the first
reset on; the simulation stops at the first difference.
`--reference-control` gives the unit of this tree waits that last one clock
more and passes only if the comparison stops, and `--negative` with
`--reference` passes only if the comparison stops the mutant.

Results and figures are in
`verification/compact-execution-unit-20261121.json` and
`verification/area-reduction-20261126.json`.
