# Release review — 12 November 2026

Baseline: `c8cc71f3067b849f21da8d125c6d726c5b129e4e`.
The review did not change the revision that the machine cores use.

## Findings and corrections

The component lacked the BRANCH_FILL interrupt-boundary correction already applied by PC1512. Ported that fix; all 36 pre-fix cases fail and corrected cases pass. Fixed 20 build-directory junction guards, stale fallback metadata and incorrect bus_cancel documentation.

## Validation

45 bank units; 468 pin scenarios; 36 branch regressions; 144 directed EU records; 36000 SST architecture/operand comparisons; 9 timing-fixture captures plus 2 defective host fixtures; 2524288 arithmetic checks.

[Exact results and hashes](../evidence/review-20261112/summary.json).
Failed baselines and full logs remain in the review build archive. Expected
negative failures are distinct from tool failures; no hardware expectation is
replaced with a DUT-generated answer.

## Fidelity and optimization boundaries

Documented 8086 functional architecture with declared digital/timing policies. SST is CMOS data, not physical NMOS qualification.

Retain qualified shared arithmetic. Audit host-local register/prefetch derivatives separately before upstreaming; no new area claim.

No new full-core fit, board timing, commercial BIOS/DOS boot or physical test
is claimed. Changed RTL needs host regression and fit/timing before adoption.
Unchanged logic does not imply every silicon behavior is known. No module is
removed merely to achieve an area target.

## Source-package preparation

README and current interface material are reviewed in English. New tests,
source lists where needed and limitations accompany the code. Historical
intake/provenance records are retained; additive maintenance records bind
changes to baseline/current hashes. Package checks verify file integrity,
local Markdown links, replacement characters and unexpected binary payloads.
Licenses, required reference records and reproducible audio originals are
intentional source-package contents, not temporary waste.

The review did not include a release, an update of the machine cores that use
the component, or any operation on a board (SD copy, JTAG, ARM or flash).
Primary recommendation: **correct incrementally**.
