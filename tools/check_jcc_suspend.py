# SPDX-License-Identifier: GPL-3.0-or-later
"""Taken Jcc must not let the BIU refill a short queue before the redirect.

Chains of taken conditional jumps to the next instruction are compared with the
same chains of JMP short. SingleStepTests/8086 only starts instructions with a
full queue, where one code fetch is still launched two clocks after the
displacement is read; that case is covered by the timing suite and must not
change. Here the queue is nearly empty at every jump, so a BIU that is not
suspended starts further fetches that are only flushed. No hardware vector
covers a short queue, so the check is a bound taken from the full-queue
traces, not a locked DUT value: a taken Jcc costs at least as much as JMP short
in the same chain and at most one code fetch (four clocks) more.
"""
import argparse, hashlib, json
from pathlib import Path
from toolchain import ROOT
from cpu_eu import initial
from cpu_isolated import ram, execute

# (flags OF,SF,ZF,PF,CF set) -> every opcode 70-7F is exercised taken and not taken.
FLAG_SETS=(0xf002,0xf002|0x8c5)
def taken(op,flags):
 o,s,z,p,c=(flags>>11)&1,(flags>>7)&1,(flags>>6)&1,(flags>>2)&1,flags&1
 return bool([o,c,z,c|z,s,p,s^o,z|(s^o)][(op&15)>>1])^bool(op&1)

def chain(name,op,count,flags,delay):
 regs=initial(ax=0x1234,bx=0,flags=flags)
 return {'id':f'{name}-n{count}-w{delay}','delay':delay,'async':0,'phase':0,'scenario':0,'limit':20000,
         'regs':regs,'ram':ram(regs,[op,0]*count+[0x43,0xf4]),'query':[]}

def per_jump(executable,op,flags,delay):
 cases=[chain(f'{op:02x}-{flags:04x}',op,n,flags,delay) for n in (8,24)]
 seen=execute(executable,cases)
 for c,x in zip(cases,seen):
  assert x['passed'] and x['regs'][3]==1,x   # INC BX after the chain ran exactly once
 return (seen[1]['clocks']-seen[0]['clocks'])/16

def measure(executable):
 rows={}
 for delay in (0,1):
  jmp=per_jump(executable,0xeb,0xf002,delay)
  for op in list(range(0x70,0x80))+list(range(0x60,0x70)):
   for flags in FLAG_SETS:
    rows[f'{op:02X}/{flags:04X}/w{delay}']={'taken':taken(op,flags),'clocks':per_jump(executable,op,flags,delay),'jmp_short':jmp}
 return rows

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--executable',required=True,type=Path)
 p.add_argument('--baseline-executable',type=Path)
 p.add_argument('--output',required=True,type=Path)
 a=p.parse_args();out=a.output.resolve()
 if out.exists() or not out.is_relative_to((ROOT/'build').resolve()):p.error('new output under build/ required')
 out.mkdir(parents=True)
 rows=measure(a.executable)
 (out/'observations.json').write_text(json.dumps(rows,indent=2)+'\n',encoding='utf-8')
 for name,r in rows.items():
  if r['taken']:assert r['jmp_short']<=r['clocks']<=r['jmp_short']+4+int(name[-1]),(name,r)   # one fetch, plus its wait states
  else:assert r['clocks']<r['jmp_short'],(name,r)
 detected=False
 if a.baseline_executable:
  base=measure(a.baseline_executable)
  (out/'baseline-observations.json').write_text(json.dumps(base,indent=2)+'\n',encoding='utf-8')
  assert all(base[k]['clocks']>base[k]['jmp_short']+4+int(k[-1]) for k in base if base[k]['taken']),'baseline is not the pre-fix core'
  assert all(base[k]['clocks']==rows[k]['clocks'] for k in rows if not rows[k]['taken']),'not-taken timing changed'
  detected=True
 result={'passed':True,'chains':len(rows),'pre_fix_defect_detected':detected,
         'source_sha256':hashlib.sha256((ROOT/'rtl/cpu/palim8086_eu.sv').read_bytes()).hexdigest(),
         'executable_sha256':hashlib.sha256(a.executable.read_bytes()).hexdigest(),
         'hardware_reference':False,'physical_NMOS_tested':False}
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8');print(json.dumps(result))
if __name__=='__main__':main()
