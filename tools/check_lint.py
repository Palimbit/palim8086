# SPDX-License-Identifier: GPL-3.0-or-later
"""Lint the production RTL with Verilator -Wall; any warning fails.

Each integration level and each support-chip model is linted as a top, and
the three CPU tops a second time with COMPACT_EXECUTION_UNIT=1. The
only waivers are the commented lint_off regions in the RTL itself. Lint is a
source-quality check, not functional, timing or hardware qualification.
"""
from toolchain import ROOT,VL,ENV,executable
import json
import subprocess
# Top module -> file list. The logical CPU must lint with the four native files alone.
TOPS={'palim8086_minimal':'rtl/native.f','palim8086_maximum':'rtl/all.f','palim8086_frontend':'rtl/all.f',
      'palim8086_isolated':'rtl/all.f','palim8284':'rtl/all.f','palim8288':'rtl/all.f'}
COMPACT=['palim8086_minimal','palim8086_maximum','palim8086_isolated']
def main():
    binary=VL/executable('bin/verilator_bin')
    version=subprocess.run([binary,'--version'],cwd=ROOT,env=ENV,capture_output=True,text=True,check=True).stdout.strip()
    failures={}
    runs=[(top,top,[]) for top in TOPS]+[(top+' COMPACT_EXECUTION_UNIT=1',top,['-GCOMPACT_EXECUTION_UNIT=1']) for top in COMPACT]
    for name,top,options in runs:
        done=subprocess.run([binary,'--lint-only','-Wall','--top-module',top,*options,'-f',TOPS[top]],
                            cwd=ROOT,env=ENV,capture_output=True,text=True)
        messages=[line for line in (done.stdout+done.stderr).splitlines() if line.startswith('%')]
        if done.returncode or messages:failures[name]=messages or ['exit '+str(done.returncode)]
    print(json.dumps({'passed':not failures,'verilator':version,'tops':[name for name,_,_ in runs],'failures':failures},indent=1 if failures else None))
    return int(bool(failures))
if __name__=='__main__':raise SystemExit(main())
