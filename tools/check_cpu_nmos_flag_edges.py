# SPDX-License-Identifier: GPL-2.0-or-later
"""Documented IF/TF return boundaries and internal-event priority programs."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,hashlib,json
from pathlib import Path
from cpu_eu import Cpu,initial,program_ram
from cpu_eu_interrupt import vector
from check_cpu_nmos_events import until,word,setup
ROOT=Path(__file__).resolve().parents[1]
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--executable',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
 a=p.parse_args();out=a.output.resolve();assert not out.exists() and out.is_relative_to((ROOT/'build').resolve());out.mkdir(parents=True);rows=[]
 def protect(d,program,flags,extra,stream,offset):
  r=initial(flags=flags);setup(d,r,program,extra);d.one();d.intr=1;before=d.retired_count
  d.step(enable=1,run=stream,start=1);until(d,lambda:d.output['retire'] or d.output['interrupt_taken'],run=stream)
  assert d.output['retire'] and d.retired_count==before+1 and d.regs['bx']==0x1234,'IF restoration failed to protect following instruction'
  until(d,lambda:d.output['interrupt_taken'],run=stream)
  assert d.output['interrupt_kind']==3 and word(d,d.regs['ss'],d.regs['sp'])==offset
  return {'saved_IP':offset,'following_instruction_completed':True}
 def flags(d,kind,stream):
  if kind in ('STI-IF0','STI-IF1'):
   return protect(d,[0xfb,0x26,0x36,0xbb,0x34,0x12,0x90],0xf002 if kind=='STI-IF0' else 0xf202,[],stream,6)
  if kind=='IRET-IF':
   extra=[[0x38000+i,b] for i,b in enumerate((0,1,0,0x10,2,0xf2))]+program_ram(initial(ip=0x100),[0xbb,0x34,0x12,0x90])
   return protect(d,[0xcf],0xf002,extra,stream,0x103)
  if kind=='MOV-ES-CLI':
   r=initial(ax=0x6000,flags=0xf202);setup(d,r,[0x8e,0xc0,0xfa,0xf4]);d.one();d.intr=1
   d.step(enable=1,run=stream,start=1);until(d,lambda:d.output['halted'],run=stream)
   for _ in range(20):d.step(enable=1,run=stream,start=1)
   assert d.regs['sp']==r['sp'] and not any(b['kind']=='A' for b in d.bus) and not(d.regs['flags']&0x200)
   return {'INTR_masked_by_protected_CLI':True}
  if kind in ('POPF-IF','POPF-set-TF','POPF-clear-TF'):
   initial_flags=0xf102 if kind=='POPF-clear-TF' else 0xf002
   popped=0xf202 if kind=='POPF-IF' else 0xf102 if kind=='POPF-set-TF' else 0xf002
   r=initial(flags=initial_flags);setup(d,r,[0x9d,0xbb,0x34,0x12,0x90],[[0x38000,popped&255],[0x38001,popped>>8]])
   d.one();assert d.regs['ip']==1 and d.regs['flags']==popped
   if kind=='POPF-IF':d.intr=1
   if kind=='POPF-set-TF':
    before=d.retired_count;d.step(enable=1,run=stream,start=1)
    until(d,lambda:d.output['retire'] or d.output['interrupt_taken'],run=stream)
    assert d.output['retire'] and d.retired_count==before+1 and d.regs['bx']==0x1234
   until(d,lambda:d.output['interrupt_taken'],run=stream)
   saved=4 if kind=='POPF-set-TF' else 1
   assert word(d,r['ss'],d.regs['sp'])==saved and d.output['interrupt_kind']==(3 if kind=='POPF-IF' else 1)
   return {'saved_IP':saved,'interrupt_kind':d.output['interrupt_kind']}
  if kind=='IRET-TF':
   r=initial();extra=[[0x38000+i,b] for i,b in enumerate((0,1,0,0x10,2,0xf1))]+program_ram(initial(ip=0x100),[0xbb,0x34,0x12,0x90])
   setup(d,r,[0xcf],extra);d.one();assert d.regs['ip']==0x100
   before=d.retired_count;d.step(enable=1,run=stream,start=1)
   until(d,lambda:d.output['retire'] or d.output['interrupt_taken'],run=stream)
   assert d.output['retire'] and d.retired_count==before+1 and d.regs['bx']==0x1234
   until(d,lambda:d.output['interrupt_taken'],run=stream)
   assert d.output['interrupt_kind']==1 and word(d,r['ss'],d.regs['sp'])==0x103
   return {'saved_IP':0x103,'IRET_not_self_trapped':True}
  raise AssertionError(kind)
 def priority(d,kind,stream):
  program={'INT3':[0xcc],'INT-imm':[0xcd,0x20],'DIV0':[0xf6,0xf3]}[kind]
  number={'INT3':3,'INT-imm':0x20,'DIV0':0}[kind]
  r=initial(ax=100,bx=0,flags=0xf202)
  setup(d,r,program+[0x90],vector(number,0x6000,0x20)+program_ram(initial(cs=0x6000,ip=0x20),[0x90]))
  before=d.retired_count;d.step(enable=1,run=stream,start=1)
  until(d,lambda:d.output['consumed'] and d.output['first'],run=stream)
  d.nmi=1;until(d,lambda:d.output['retire'],run=stream)
  assert not d.output['interrupt_taken'] and d.retired_count==before+1 and d.regs['cs']==0x6000 and d.regs['ip']==0x20
  assert d.regs['sp']==r['sp']-6 and word(d,r['ss'],d.regs['sp'])==len(program)
  until(d,lambda:d.output['interrupt_taken'],run=stream)
  assert d.output['interrupt_kind']==2 and d.regs['sp']==r['sp']-12
  assert word(d,r['ss'],d.regs['sp'])==0x20 and word(d,r['ss'],d.regs['sp']+2)==0x6000
  assert not any(b['kind']=='A' for b in d.bus)
  return {'internal_event_completed_before_NMI':True,'depth':2}
 for delay in (0,1,7):
  for stream in (0,1):
   for kind in ('STI-IF0','STI-IF1','IRET-IF','MOV-ES-CLI','POPF-IF','POPF-set-TF','POPF-clear-TF','IRET-TF','INT3','INT-imm','DIV0'):
    name=f'{kind}-run{stream}-wait{delay}';d=Cpu(a.executable,delay,out/(name+'.jsonl'))
    try:
     detail=priority(d,kind,stream) if kind in ('INT3','INT-imm','DIV0') else flags(d,kind,stream)
     rows.append({'name':name,'passed':True,**detail})
    finally:d.close()
 names=['rtl/cpu/palim8086_eu.sv','rtl/cpu/palim8086_biu.sv','rtl/cpu/palim8086_queue.sv','rtl/cpu/palim8086_minimal.sv','sim/cpu_eu_bridge.cpp','tools/cpu_eu.py','tools/check_cpu_nmos_events.py','tools/check_cpu_nmos_flag_edges.py','verification/8086/nmos-event-contract.json']
 hashes={n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in names}
 compiled=json.loads((a.executable.resolve().parent.parent/'result.json').read_text())
 # An executable built with --execution-unit also compiled the compact unit.
 for n in compiled['compiled_rtl_sha256']:hashes.setdefault('rtl/cpu/'+n,hashlib.sha256((ROOT/'rtl/cpu'/n).read_bytes()).hexdigest())
 assert all(hashes['rtl/cpu/'+n]==h for n,h in compiled['compiled_rtl_sha256'].items())
 for n in names:
  dest=out/'source-snapshot'/n;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes((ROOT/n).read_bytes())
 result={'passed':True,'cases':rows,'source_sha256':hashes,'executable_sha256':hashlib.sha256(a.executable.read_bytes()).hexdigest(),'physical_NMOS_observed':False,'VDU_SDRAM_modified':False}
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({'cases':len(rows),'passed':True}))
if __name__=='__main__':main()
