# Retained PC1640 DECODE sharing

This change was made on top of revision d74cf7c. It keeps the
BRANCH_FILL fix and shares the ModR/M GPR read selectors with DECODE
reads, retaining the qualified PC1640 EU byte for byte. No READY, CPU frequency,
cache size, architectural state or instruction cycle count is changed.

The adaptation and source hashes are recorded in
`verification/pc1640-decode-sharing-20261112.json`; the complete source delta
is in `contrib/pc1640-decode-sharing.patch`. The original attribution and
the GPL notices on verification tools are retained. The isolated main-pin
consumer experiment proved EFI half-edge equivalence for 5076 programs,
including a byte-half negative control, against this qualified EU.

Combined consumer tests and routed SiDi qualification are recorded by PC1640;
this change alone is not evidence of a physical board test. No other machine
core was edited.
