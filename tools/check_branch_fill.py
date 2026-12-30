# SPDX-License-Identifier: GPL-3.0-or-later
"""STI/JMP/CLI interrupt-boundary regression, derived from PC1512 branch_fill_fix.py.
The CPU logic and this test, like its source tool, are GPL-3.0-or-later.
"""
import argparse, hashlib, json
from pathlib import Path
from toolchain import ROOT
from cpu_eu import initial
from cpu_isolated import ram, execute

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--executable',required=True,type=Path)
 p.add_argument('--baseline-executable',type=Path)
 p.add_argument('--output',required=True,type=Path)
 a=p.parse_args();out=a.output.resolve()
 if out.exists() or not out.is_relative_to((ROOT/'build').resolve()):p.error('new output under build/ required')
 out.mkdir(parents=True);cases=[]
 # Intel 8086 Family User Manual 9800722-03, STI: defer INTR only through
 # the following instruction. That instruction is JMP, not the target CLI.
 for delay in (0,1,7):
  for sync in (0,1):
   for phase in range(6):
    regs=initial(ax=0x1234,bx=0,flags=0xf002)
    extra=[[0x80,0x10],[0x81,0],[0x82,0],[0x83,0x50],[0x50010,0x43],[0x50011,0xcf]]
    cases.append({'id':f'branch-irq-w{delay}-a{sync}-p{phase}','delay':delay,'async':sync,'phase':phase,'scenario':1,'limit':10000,'regs':regs,'ram':ram(regs,[0xfa,0x90,0xfb,0xeb,0,0xfa,0xf4],extra),'query':list(range(0x37ffa,0x38000))})
 (out/'cases.json').write_text(json.dumps(cases,indent=2)+'\n',encoding='utf-8')
 observations=execute(a.executable,cases)
 (out/'observations.json').write_text(json.dumps(observations,indent=2)+'\n',encoding='utf-8')
 for c,x in zip(cases,observations):
  assert x['passed'] and x['acks']==2 and x['events']==1 and x['regs'][3]==1,x
  stack=dict(x['ram']);ip=c['regs']['ip']+5
  assert (stack[0x37ffa]|stack[0x37ffb]<<8)==ip,x
  assert (stack[0x37ffe]|stack[0x37fff]<<8)&0x200,x
 detected=False
 if a.baseline_executable:
  baseline=execute(a.baseline_executable,cases)
  (out/'baseline-observations.json').write_text(json.dumps(baseline,indent=2)+'\n',encoding='utf-8')
  assert all(not x['passed'] and 'combined execution watchdog' in x['error'] for x in baseline)
  detected=True
 result={'passed':True,'cases':len(cases),'pre_fix_defect_detected':detected,'source_sha256':hashlib.sha256((ROOT/'rtl/cpu/palim8086_eu.sv').read_bytes()).hexdigest(),'executable_sha256':hashlib.sha256(a.executable.read_bytes()).hexdigest(),'physical_NMOS_tested':False}
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8');print(json.dumps(result))
if __name__=='__main__':main()
