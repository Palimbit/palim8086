# palim8086

An Intel 8086-compatible CPU core in SystemVerilog, written for FPGA
recreations of 1980s computers.

**License: [GPL-3.0-or-later](LICENSE).** It is free software, and any core
that includes it has to be distributed with its source under the same terms.

It started life inside an Amstrad PC1512 core, was later improved while
working on the PC1640, and has since been pulled out into its own project so
that any 8086 machine can use it. The Amstrad PC1512, PC1640 and PC2086 cores
use it. Nothing in the CPU knows about a particular
computer: there is no memory map, no BIOS and no board logic in here.

"Intel" and "Amstrad" are named only to say what the core is compatible with
and which machines use it. This project is not affiliated with or endorsed by
Intel or Amstrad.

Internally it follows the real chip: an execution unit (EU), a bus interface
unit (BIU) and a six-byte prefetch queue between them, with a 16-bit data path
and a 20-bit address bus.

## Version

0.1.0

The tag `v0.1.0` of this repository marks the commit of this version. Its RTL is
the one of commit `6a8d762` of `palim8086-dev`, the development repository.

## Status

This is a first, experimental release. In simulation the core passes its own directed tests
and the subset of the SingleStepTests/8086 vectors described under
[Testing](#testing), and earlier revisions boot the original BIOS and DOS
inside the Amstrad PC1512 core it comes from. It has not been compared signal
by signal against a physical NMOS 8086, and it has only been built with
Quartus for Cyclone IV.
[What is and is not covered](#what-is-and-is-not-covered) has the details.

On a Cyclone IV E (EP4CE22, speed grade 8) the CPU alone takes about 8,400
logic elements, and Quartus reports a maximum clock of around 27 MHz. Take
those figures as a rough guide; your own core will fit differently.

## How it was made

This core was made with generative AI through agentic development: AI coding
agents did the work under the author's direction.

The tests in this repository are the evidence that it works.

## Experimental, no warranty

Treat this as an experimental project for retrocomputing and learning. It is
not ready for production use and is not meant for commercial, industrial or
safety-related designs.

As the GPL says, it comes with no warranty of any kind. If you use it, you do
so at your own risk, and the author accepts no responsibility for the results.

## Using it in a core

There are three top-level modules. Pick the one that matches how much of the
original board you want to model:

| Top module | What you get | What your core provides |
| --- | --- | --- |
| `palim8086_minimal` | The CPU with a simple request/acknowledge interface for memory and I/O | A clock, synchronous inputs and an adapter to your memory and devices |
| `palim8086_maximum` | The CPU with a maximum-mode bus and 8288-style control signals | A clock, a synchronized READY, bus resolution and devices |
| `palim8086_isolated` | The pin-level CPU, including 8284-style clock and reset generation | The EFI clock, the external pins and a resolved bus |

Most FPGA cores want `palim8086_minimal`: it is the smallest, and it needs
only the files listed in `rtl/native.f`. The other two need the files in
`rtl/all.f`.

A core that is short of logic can set the parameter `COMPACT_EXECUTION_UNIT`
to 1 on any of the three. It builds a smaller implementation of the execution
unit, `palim8086_eu_compact.sv`, with the same results and the same clock
schedule; the default builds `palim8086_eu.sv`.
[docs/compact-execution-unit.md](docs/compact-execution-unit.md) describes
it. Both file lists include that file; a core that leaves the parameter
alone does not need it.

[docs/interface.md](docs/interface.md) describes the signals, how a request
is completed, READY, reset, interrupts and clocking.

### The 8284 and 8288 models

On a real board the 8086 sits next to two Intel support chips, and the
pin-level tops need them, so digital models of both are included. They are
not part of the CPU, and `palim8086_minimal` uses neither.

| Module | Chip | What it does | What it leaves out |
| --- | --- | --- | --- |
| `palim8284` | 8284 clock generator | Divides EFI by three to make CLK, derives PCLK, synchronizes RESET and READY | The crystal oscillator, Schmitt inputs and analog delays |
| `palim8288` | 8288 bus controller | Decodes S2:S0 into ALE, DEN, DT/R and the memory, I/O and INTA commands | I/O bus mode, MCE/PDEN and pad delays |

### Not included

There is no 8087. ESC and WAIT are decoded, but there is no coprocessor
behind them. RAM, ROM, video, DMA and storage belong to the machine, not to
the CPU.

## Testing

You need Python 3.10 or later, Verilator, a C++20 compiler and GNU make. A few
queue tests also use Icarus Verilog. The scripts do not download anything and
never touch hardware. Development is done on Windows with MSYS2 UCRT64; other
platforms should work but are not tested.

If the tools are not on your PATH, point to them with these variables:

| Variable | Value |
| --- | --- |
| `PALIM_VERILATOR_HOME` | Directory containing `bin/` and `share/verilator/` |
| `PALIM_TOOLCHAIN_BIN` | Directory with the C++ compiler |
| `PALIM_MAKE` | Path to GNU make |
| `PALIM_IVERILOG_HOME` | Icarus Verilog directory (optional) |
| `PALIM_QUARTUS_BIN` | Quartus `bin64` directory (optional, area studies only) |

The basic checks:

```sh
python -m unittest discover -s tools/tests -v
python tools/check_lint.py
python tools/run_cpu_isolated.py --output build/isolated
python tools/check_cpu_isolated.py --executable build/isolated/obj_dir/Vpalim8086_isolated.exe --only directed --output build/directed
python tools/check_branch_fill.py --executable build/isolated/obj_dir/Vpalim8086_isolated.exe --output build/branch-fill
```

`check_lint` runs Verilator with `-Wall` on every top-level module and fails
on any warning. `run_cpu_isolated` only builds the simulation model; the two
commands after it run the tests. Each `--output` directory has to be new and
inside `build/`. On Linux and macOS, drop the `.exe`.

### SingleStepTests vectors

The larger tests replay the
[SingleStepTests/8086](https://github.com/SingleStepTests/8086) vectors by
Daniel Balsom. They are not shipped with this repository. Download them
yourself at commit `e71c68d215a6bb8c356bd4cb3842de3bef345ca9`; the hashes
the scripts expect are in `verification/8086/sources.json`.

```sh
python tools/run_cpu_eu.py --output build/eu --corpus /path/to/v1 --opcodes 00,29,33,74,A1,A4 --latencies 0,1,7 --limit 2000
python tools/run_cpu_timing_suite.py --output build/timing --executable build/eu/obj_dir/Vpalim8086_minimal.exe --corpus /path/to/v1 --opcodes 00,A1 --limit 2000
```

The first command checks results: registers, flags and memory. The second
checks cycle-level timing. They are separate claims, and passing one says
nothing about the other.

## What is and is not covered

The goal is the documented 8086 integer instruction set.
[verification/8086/eu-interface.json](verification/8086/eu-interface.json)
lists the encodings that are implemented. Undefined opcodes and undefined
flags are not guaranteed to match real silicon.

Some limits worth knowing before you rely on it:

- The SingleStepTests vectors were captured from a CMOS part (P80C86A-2).
  Matching them does not prove the timing of the original NMOS 8086.
- Those vectors do not cover interrupts, single-step, LOCK or HLT on their
  own. This project's directed tests fill that gap.
- The input synchronizers are ordinary FPGA practice. They do not model the
  analog sampling windows of the real pins.
- The BIOS and DOS boots were done in the Amstrad PC1512 core. They show
  that the CPU works there, not that every instruction is right or that
  another machine will boot.
- All of the above is simulation. Fitting, timing closure and testing on a
  board are the job of the core that uses the CPU.

[docs/validation.md](docs/validation.md) goes through the evidence, and
[docs/release-review.md](docs/release-review.md),
[docs/area-optimizations.md](docs/area-optimizations.md),
[docs/modrm-selectors.md](docs/modrm-selectors.md) and
[docs/compact-execution-unit.md](docs/compact-execution-unit.md) explain
specific design decisions.

## License

Copyright (c) 2026 rtzor (Palimbit).

palim8086 is released under the
[GNU General Public License, version 3 or later](LICENSE)
(GPL-3.0-or-later). That is the only license it is offered under.

In practice: if you distribute an FPGA core that includes this CPU, the core
has to be distributed with its source under compatible terms.

Some verification tools carry a
[GPL-2.0-or-later](LICENSES/GPL-2.0-or-later.txt) header and are used here
under the "or later" option. The SingleStepTests vectors are MIT-licensed by
Daniel Balsom and are not bundled. [NOTICE.md](NOTICE.md) has the full
credits.

The repository contains no BIOS images, disks, fonts, manuals or Intel
microcode.

## Project history and records

Until 19 November 2026 the modules were called `pc1512_*`, after the first
machine they were written for. They were renamed before the first release and
there are no compatibility aliases.

The project keeps a hash trail of where every file came from, in
`verification/`. Records and evidence written before the rename
still use the old names, and so do a few report format identifiers such as
`pc1512-cpu-case-v1`; that is intentional. These commands check the trail:

```sh
python tools/check_export.py
python tools/check_release.py
python tools/rename_record.py
```

They verify file inventories and hashes. They say nothing about whether the
CPU works.

Development happens in a private repository, `palim8086-dev`. This
repository, `palim8086`, receives the versions that are released.
