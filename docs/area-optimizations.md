# Preserve the qualified PC1640 CPU area rewrites

The initial shared CPU export used the older arithmetic expressions. This
branch retains the optimized PC1640 EU with LF line endings, so adopting the shared
component does not discard its SiDi headroom. Interfaces, state transitions,
instruction scheduling, flags and memory transactions remain unchanged.

Three algebraic rewrites are retained:

- Select the two effective-address operands before one adder.
- Share a 17-bit modular add/subtract chain, preserving carry and borrow bits.
- Select the signed 16-bit string stride once for both index updates.

The equivalent `decode_repeat_mode` declaration is also at the original PC1640
location. Its expression is unchanged. Source identity and authorship are in
`verification/area-optimization-origin.json`; the original export inventory
retains its intake hash and records the derived EU in `export_sha256`.

`tools/run_area_equivalence.py` extracts the actual production expressions and
compares them with the pinned original EU, including all byte operands/carry
combinations, one million word/effective-address samples and all 16-bit string
positions with both widths and directions. It also checks that the remaining
RTL differs only by comments, whitespace and declaration position.

```text
python tools/run_area_equivalence.py --output build/area-arithmetic --baseline-eu /path/to/original-78c7159-EU.sv
python -m unittest discover -s tools/tests
python tools/run_cpu_eu.py --output build/area-eu --corpus /path/to/pinned-corpus --opcodes 00,29,33,74,A1,A4 --latencies 0,1,7 --limit 2000
python tools/run_cpu_isolated.py --output build/area-isolated
python tools/check_cpu_isolated.py --executable build/area-isolated/obj_dir/Vpalim8086_isolated.exe --output build/area-isolated-directed --only directed
```

The baseline input must have SHA-256
`515a64ad0c994e25103075cdb7605bf2c20a74a2af2e9e3ab73bb51cf42c0104`.
The comparison covers the execution unit as it was when the rewrites were
adopted. Corrections made since then change other parts of
`palim8086_eu.sv`, so the runner refuses the present file ("Unexpected
functional RTL changes"). To compare a later change with an earlier revision
use `--reference` ([compact-execution-unit.md](compact-execution-unit.md)).
No original CPU duplicate, BIOS, media or external executor is included.

PC1640 consumer comparisons and the new component results are recorded in
`evidence/area-20261028/summary.json`. The full original SiDi configuration
includes PEGA1A, 640 KiB/parity, A/B/HD, EMS, AdLib/Covox and converted output.
Resource counts must be compared with the same top, device, seed and constraints;
they are not a standalone CPU area claim. Physical silicon/pad timing and the
existing external SPI limit remain outside these functional comparisons.

Observed results: 45 unit tests, 2,524,288 arithmetic checks, 36,000 SST
architecture/operand comparisons, 144 directed EU records and 468 directed
pin cases pass. The PC1640 retains all 66 saved trace/observation files and
its integrated peripheral/video results. Full original SiDi use falls from
21,964 to 21,871 LE, saving 93 LE, with 64/66 M9K and 449 LE free. The rebuilt
RBF is byte-identical to the earlier optimized PC1640 (SHA-256
`dfbc0492d49e3311047b5f6e6960869cc5f9adba6aad496a007a6eaef5015ca5`).
The existing SPI output setup gap remains; no timing constraints were relaxed.

## Shared selectors, 12 November 2026

The later [ModR/M promotion](modrm-selectors.md) is validated separately. The
arithmetic guard reverses only its hash-locked seven-hunk recipe before
comparing unrelated RTL; it still extracts and tests the actual production
arithmetic expressions. The guard rejects any unexpected source change.
