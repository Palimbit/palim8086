# Shared ModR/M register selectors

The EU selects each ModR/M register word once and selects its byte half after
that word selection. Word operands address all eight general registers. Byte
operands address AX, CX, DX or BX; bit 2 of a three-bit byte-register code
selects its high or low half. Direction selection reuses the same values for
MOV, ALU, exchange and shift operations.

This transfers the existing PC1512 consumer optimization into palim8086.
It does not change ports, opcodes, flags, retirement, instruction scheduling,
memory transactions or bus timing. The shared maximum/isolated interfaces
retain their synchronized READY behavior. The PC1512's board-qualified RAM
READY acceleration remains entirely in its consumer profile.

`verification/modrm-promotion-20261112.json` preserves the source revision and
before/after EU hashes. The historical extraction inventory is unchanged;
the additive maintenance inventory records the updated production source.

Run the selector regression against the pinned pre-promotion EU, provided as
an external input; the earlier CPU implementation is not duplicated here:

```sh
python tools/check_modrm_equivalence.py --baseline-eu /path/to/pre-promotion-eu.sv --output build/modrm-equivalence --negative-control
python tools/run_cpu_eu.py --output build/modrm-eu --corpus /path/to/v1 --opcodes 00,29,33,74,A1,A4,88,89,8A,8B --latencies 0,1,7 --limit 2000
```

The first test runs 4,608 ModR/M programs and 468 directed pin programs and
compares architecture, operands, queue, bus pins and EU state at every EFI
half-edge. Its optional wrong-byte-half mutation must change the observations
and trace. The second test checks architecture and operands against independent
CMOS SingleStepTests vectors, plus the existing directed EU assertions.
These tests do not qualify every NMOS stepping or the physical timing of a
particular FPGA consumer. Complete-core resource/timing results belong to each
consumer; no standalone IP area saving is inferred.

Exact results are retained in `evidence/modrm-20261112/summary.json`.

Observed: 5,076 program traces match across 576,635,760 bytes of half-edge data.
The wrong-byte-half control differs as required. All 60,000 SST comparisons,
144 directed EU cases, 36 BRANCH_FILL cases, 45 bank units and 2,524,288
arithmetic comparisons pass. Full original BIOS/DOS and FPGA measurements
remain consumer evidence, not a new standalone claim.
