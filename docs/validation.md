# Validation and limits

## Review of 2026-11-12

- 45 bank unit tests pass.
- 468 directed pin-level scenarios pass with both the baseline and corrected CPU.
- 36 STI/JMP/CLI cases fail by watchdog with the baseline and pass with the fix;
  each verifies one interrupt, two INTA cycles, BX increment and saved IP/IF.
- 144 directed EU records and 36,000 SST architecture/operand comparisons pass:
  2,000 cases each of 00/29/33/74/A1/A4, with wait profiles 0/1/7.
- Nine reused timing-fixture captures pass architecture, operands, bus, queue,
  QS and cycle count. Two defective host fixtures are detected independently.
- 2,524,288 arithmetic checks preserve the existing area rewrites. The explicit
  BRANCH_FILL correction is normalized separately and tested by its own runner.

This is a bounded regression, not a fresh full 323-file timing campaign.
No CoreMach executable, commercial BIOS/DOS or physical NMOS CPU is run here.
No complete-core fit or resource saving is claimed for that review.
The known BIOS/DOS/board results remain properties of their dated consumers.

## Historical evidence

`evidence/extraction-20261028` records the original ten-file extraction and its
45 units, 468 pin scenarios, 60 frontend cases, 32 maximum-mode cases and SST
subset. `evidence/area-20261028` records the later arithmetic qualification.
Those artifacts and their hashes are preserved, not rewritten as current tests.
The original EU runner-name collision and earlier host-fixture defects remain
recorded in that history; they were not corrected by changing expected CPU data.

Later source/doc/test changes are recorded in verification/maintenance-20261112.json,
evidence/review-20261112/summary.json and the later
verification/maintenance-*.json manifests. The export checker follows that
explicit maintenance chain without altering the historical intake inventory.

## Hardware/reference boundaries

SST uses P80C86A-2 CMOS data; it does not independently cover IF/TF, LOCK or HLT.
Directed interrupt/pin tests complement that gap but do not turn CMOS traces into
physical NMOS observations. CoreMach is an optional external 8088 functional
reference for shared ISA and defined flags, not 8086 timing, queue or undefined-
flag equivalence. Analog READY/NMI sampling, pad behavior and silicon stepping
limits still require physical evidence.

The STI boundary follows Intel's 8086 Family User's Manual, 9800722-03 (October
1979), chapter2: the instruction following STI executes before a pending
interrupt is admitted. [Manual archive index](https://bitsavers.trailing-edge.com/components/intel/8086/).
The logical-bus contract is separately checked against the actual RTL: redirects
poison/drain a fetch; bus_cancel only indicates reset.

## Optimization review

Keep the qualified shared adder, effective-address selection and string stride.
Do not delete state/queue/debug ports solely because one host ties them off:
unused observers can be pruned by synthesis and are valuable to verification.
New changes need
independent architectural, interrupt and bus/timing checks before host adoption.

Primary recommendation: **correct incrementally**. This review prepares the
known boundary fix and reproducible tooling; it does not certify full silicon
fidelity or authorize publication/board programming.

## Compact execution unit (2026-11-21)

`COMPACT_EXECUTION_UNIT=1` builds a second implementation of the execution
unit. The tests above run on either one, and a lockstep build compares the two
on every clock. [compact-execution-unit.md](compact-execution-unit.md) has the
method and `verification/compact-execution-unit-20261121.json` the results.

## Area reduction (2026-11-26)

The compact execution unit was reduced in area without changing a result, a
clock or a bus cycle; the standard unit is the file it was. Each change was
compared with the CPU as it was before them (`--reference`, see
[compact-execution-unit.md](compact-execution-unit.md)): both in one
simulation, every output of the top on both edges of every clock, over the
tests above, 100 cases of each of the 260 opcode vector files at hand, and
2,000 cases of each instruction that the arithmetic changes touch. A unit
that waits one clock too long and the negative controls of the runners have
to stop that comparison, and do.

`verification/area-reduction-20261126.json` has the counts, the synthesis
figures and the static timing of the fits. Those figures measure area and
timing; they are not tests of function, and nothing was tried on a board.

## AF after the shifts (2026-12-30)

Intel leaves AF undefined after `SHL`, `SHR` and `SAR`, and the vectors mask
it. All their 32,000 captures of these instructions, and of the undocumented
`SETMO` form, agree on one rule, for bytes and words, registers and memory, and
every count: `SHL` leaves the carry out of bit 3 of its last step, the others
clear AF, and a count of zero changes nothing. The 32,000 captures of the
rotates keep AF. The execution units follow that rule since this date, and
`tools/cpu_common.py` compares AF for these instructions instead of masking it.
The captures are of a P80C86A-2, a CMOS part. Those of an NMOS AMD D8088 agree
in the register forms of words that were compared.
