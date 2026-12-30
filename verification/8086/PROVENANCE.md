# Verification provenance

The CPU-only `pc1512_8086_isolated` composition and its external-pin C++
laboratory are original code, GPL-3.0-or-later. They connect our existing clock/input, CPU
and 8288 modules without importing another executor or integrating board video
or SDRAM. The mixed-program/coverage/evidence tools use the existing GPL common
bank and retain GPL-2.0-or-later. CoreMach is executed separately from its
previously scanned, exact pinned source/build; only functional defined-state
and operand-byte observations are compared. Its per-instruction cold8088queue
does not qualify8086prefetch or NMOS timing. No CoreMach C, Intel microcode or
z8086 RTL is copied into the new composition. Decode admission of malformed
group encodings is explicitly distinct from documented or silicon behavior.

`tools/cpu_common.py`, `tools/cpu_coremach.py` and their tests are
GPL-2.0-or-later. The external CoreMach runner protocol and separation of
register, operand and queue observations follow CoreMach at
`2000735976cd1ec569be7fa00b05b71ca9c7e143`, particularly
`tools/run_8088_conformance.py` and `tests/engine/cpu_808x_vector_runner.c`.
CoreMach's component is a derived rewrite, with Andrew Jenner, Miran Grca and
CoreMach/BluMach contributors recorded in its `provenance/components.json`.
No C CPU source, microcode or RTL is copied into this repository. This is not
a clean-room claim. The GPL-2.0 text is in `LICENSES/GPL-2.0-or-later.txt`
at the repository root.

`rtl/cpu/pc1512_8086_queue.sv`, `rtl/cpu/pc1512_8086_biu.sv`,
`sim/cpu_queue_tb.sv` and `sim/cpu_biu_bridge.cpp` are newly written code,
GPL-3.0-or-later.
They contain no CoreMach CPU/BIU C implementation, z8086 RTL or Intel microcode.
The host `cpu_biu.py`/`run_cpu_biu.py` uses the existing GPL common bank and
retains that license. Hardware concepts and external trace formats inform the
contract; this is not a translation of CoreMach's executor into RTL.

The new `pc1512_8086_eu.sv` and `pc1512_8086_minimal.sv`, plus the EU C++
bridge, are original code, GPL-3.0-or-later. The byte/word ADD equations, instruction decoder and
EU control are newly written for this limited subset; no C executor, tables
or microcode are imported. `cpu_eu.py`/`run_cpu_eu.py` use the existing GPL
common bank and retain GPL-2.0-or-later. Initial SST bytes are test data; all
instructions are fetched through the real RTL BIU/queue. No expected operand
addresses or write results are injected as EU commands.

The expanded ADD/MOV directed checker `cpu_eu_data.py` and evidence collector
also retain GPL-2.0-or-later. The common loader's optional opcode list preserves
its earlier default; nine additional SST input hashes use the same pinned
revision. The functional reference provenance does not imply a new CoreMach run.

8086 lane/trace decoding is newly written for the documented SingleStepTests
format. Corpus files remain external, byte-identical and MIT (Daniel Balsom,
2025); their exact revision and hashes are in `sources.json`. Runtime requests
retain the complete original record and its test_hash/test_num. No executable
guest media or firmware is needed. Contract and documentation are
GPL-3.0-or-later like the project.

The CoreMach snapshot is built outside its shared checkout. A successful
functional comparison with its 8088 profile is a reference cross-check; it is
not a new 8086 implementation or an Intel/Amstrad physical validation.

The five-block roadmap keeps the same licenses: GPL-3.0-or-later EU/BIU/bridges,
GPL common-bank adapters and directed checkers. The MIT SST inputs are pinned
in sources.json, with per-phase selections in roadmap-selection.json and exact
tested source snapshots retained privately. Hardware interrupt/HLT/REP restart
programs are authored here; SST does not exercise external INTR/NMI/TF. The
Intel 1979 manual is a linked manufacturer reference, not a locally preserved
or redistributed PDF. Its priority/shadow guidance and the authored prototype
policies do not constitute physical NMOS qualification. No microcode or CPU C
executor is translated into the RTL, and no clean-room claim is made.

The EU/BIU timing extension uses the same pinned SST revision. Original
scheduling RTL (GPL-3.0-or-later) is inferred from measured bus/queue observations, without
importing an emulator executor or Intel microcode. The new continuous-execution
checker and evidence tools retain GPL-2.0-or-later. The pinned upstream README
documents that CODE reads after the initial queue return NOP; this test-fixture
rule is applied by bus kind after natural prefill, independently of expected
cycles, addresses, operands and results. Expected traces and masks are unchanged.
Actual queue actions are sampled before each RTL clock edge, including a
completion-dependent opcode read. They are projected one clock later for SST QS
comparison; no physical QS/8288/AD pins are claimed. See own-8086-timing.md for
scope and the distinction between the CMOS corpus and the Amstrad CPU.

The remaining-family timing extension retains those licenses and revision.
Nineteen additional original MIT files (A0/A2/A3/B0-BF) complete the selected
220 supported-form files. Instruction bytes beyond the naturally prefilled
queue pass through from initial RAM once before NOP fill; no expected trace
or operand result is used as an execution input. The streaming temporal suite,
fixture-defect detector and NMI-during-CALL programs are original GPL common-bank
tools. CPU scheduling remains original GPL-3.0-or-later work, inferred from observations; no
foreign executor, RTL or Intel microcode is imported. See own-8086-timing-rest.md
for development/independent-holdout separation and remaining qualification.

The full2000-record extension keeps the same220 pinned MIT input files. SST's
initial.queue is an independent initial-state snapshot: in two observed cases
its bytes differ from operand RAM at aliased addresses. The host now supplies
that snapshot through actual CODE prefill cycles, without changing data RAM or
seeding the RTL queue directly. Expected outputs/cycles remain comparison-only.
One original EU scheduling correction removes an extra exit clock when a
REP comparison stops on its condition and exhausts CX together. Three observed
REPNE records support that inference; physical NMOS semantics remain unqualified.

The early ROS probe adds an original C++ boundary harness (GPL-3.0-or-later) over
the same pin laboratory; its checker and custody tests are GPL-2.0-or-later. No
foreign CPU or peripheral source is imported. ROS v1 stays private, derives
from two hash/scan-bound clean preserved assets, and is never patched. Only
four pre-IO retirements use the pinned CoreMach8088 functional reference;
recording three outputs is not peripheral emulation or a POST pass.

The ROS continuation adds an original GPL-3.0-or-later host fixture for documented early
NMI/FDC latches,port aliases and explicit printer/NVR inputs. UART output is
recorded only;no complete8250/765/RTC source is imported. The GPL checker uses
the pinned CoreMach8088 functional checksum loop with independent prescribed
initial state;ROM and all external fixtures remain private. No VDU/SDRAM RTL
is modified or imported,and no fullPOST/NMOS timing claim is made.
