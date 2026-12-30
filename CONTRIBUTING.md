# Contributing to palim8086

The README explains how to build and test the CPU. This page has the rules a
change has to respect.

Every file keeps its licence header and its authorship. The RTL and the
original tools are GPL-3.0-or-later; some verification tools carry
GPL-2.0-or-later or GPL-3.0-or-later, as marked in each file, and keep it. The
records in `verification/` hold the source and the hash of the files, so when a
change touches one of them its record has to follow. The three commands at the
end of the README check that trail.

No 80286 core has been used as a source or as a reference. BIOS
images, fonts, disks, proprietary drivers and reference executables from
elsewhere stay out of the repository.

Be careful with what a test proves. The SingleStepTests vectors were captured
from a CMOS part, so matching them does not qualify the CPU as a physical NMOS
8086. In the same way, keep simulation, fit and timing, and tests on a
physical board as separate claims.
