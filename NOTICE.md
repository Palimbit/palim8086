# Authorship, provenance and licenses

Copyright (c) 2026 rtzor (Palimbit). Palimbit maintains this component, which
was extracted from the same author's PC1512 FPGA project; earlier private
revisions named the holder as "PC1512 FPGA contributors". It is licensed under GPL-3.0-or-later; the full text is in LICENSE.

No license had been decided during private development. Until 19 November
2026 the working files of the CPU RTL, bridges and some tools carried a
placeholder MIT header that the copyright owner had not chosen; no copy was
distributed under it. On that date the owner set GPL-3.0-or-later, the first
and only license this component has been released under. The placeholder text
is not shipped, to avoid confusion; dated records and evidence that say "MIT"
describe those private working files, not the current terms.
The same author's PC1640 project supplied the retained arithmetic area rewrites and the
BRANCH_FILL interrupt-boundary correction; their source revisions/hashes are
recorded in the corresponding verification records. Historical module names
and notices are retained.

The CPU RTL was written for this project. The z8086 core was evaluated as a
possible base early on and discarded; no z8086 code, structure or signals are
used. Older records that mention a "z8086 fallback" describe that evaluation,
not the current design. CoreMach (below) was used only as an external test
oracle, run as a separate program; none of its source or microcode is in the
RTL.

The marked verification bank and adapters retain GPL-2.0-or-later headers and
LICENSES/GPL-2.0-or-later.txt. The BRANCH_FILL checker is derived from the
GPL-3.0-or-later PC1512 branch_fill_fix.py test. GPL-2.0-or-later files keep
their headers and are distributed here under the later-version option.

verification/8086/PROVENANCE.md preserves the original intake narrative.
verification/origin.json is the historical extraction inventory; additive
maintenance records describe subsequent checked changes without rewriting it.
Paths and old stage labels in historical records are provenance, not runtime
dependencies or current qualification claims.

CoreMach revision 2000735976cd1ec569be7fa00b05b71ca9c7e143 was used as an external
8088 functional reference. Andrew Jenner, Miran Grca and CoreMach/BluMach
contributors remain credited in its preserved provenance. Its CPU C source,
microcode and executable are not included. A separately prepared reference
must retain its COPYING, AUTHORS and provenance/components.json. It is not
an 8086 bus or timing reference.

SingleStepTests/8086 revision e71c68d215a6bb8c356bd4cb3842de3bef345ca9 is an
external MIT dataset, copyright Daniel Balsom (2025). The license/reference
hashes are retained; test vectors are not bundled. Its specimen is a P80C86A-2
CMOS processor, not the PC1512 NMOS part. Intel/Amstrad publications are external
hardware references; no publication or Intel microcode is redistributed.

No ROM, font, disk image, proprietary payload or excluded CPU source is included.
Verilator, Icarus, GNU toolchains and Quartus are separately installed tools
with their own licenses, not part of this source distribution.
