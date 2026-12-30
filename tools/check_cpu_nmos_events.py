# SPDX-License-Identifier: GPL-2.0-or-later
"""Manufacturer-document event contrasts; physical NMOS clocks remain unqualified."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,hashlib,json
from pathlib import Path
from cpu_eu import Cpu,initial,program_ram
from cpu_eu_interrupt import vector,enter

ROOT=Path(__file__).resolve().parents[1]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def word(d,segment,offset):
 return sum(d.memory.memory[((segment<<4)+((offset+i)&65535))&0xfffff]<<(8*i) for i in (0,1))
def until(d,predicate,*,run=0,limit=10000):
 for _ in range(limit):
  if predicate():return
  d.step(enable=1,run=run,start=int(not run and d.output['idle']))
  assert not d.output['fault'],'unexpected unsupported opcode'
 raise AssertionError('event watchdog')
def handler():return program_ram(initial(cs=0x5000,ip=0x10),[0xcf,0x90,0xf4])
def setup(d,r,program,extra=()):
 d.load(r,program_ram(r,program)+vector(1)+vector(2)+vector(0x20)+handler()+list(extra))
def signal(d,event):
 if event!='tf':setattr(d,event,1)
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--executable',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
 p.add_argument('--diagnostic',action='store_true',help='retain failed documented contrasts; result still passed=false')
 p.add_argument('--historical',action='store_true',help='validate compiled RTL against its immutable build source snapshot instead of current RTL')
 a=p.parse_args();out=a.output.resolve();assert not out.exists() and out.is_relative_to((ROOT/'build').resolve());out.mkdir(parents=True)
 names=['rtl/cpu/palim8086_eu.sv','rtl/cpu/palim8086_biu.sv','rtl/cpu/palim8086_queue.sv','rtl/cpu/palim8086_minimal.sv','sim/cpu_eu_bridge.cpp','tools/cpu_eu.py','tools/cpu_eu_interrupt.py','tools/check_cpu_nmos_events.py','verification/8086/nmos-event-contract.json']
 compiled=json.loads((a.executable.resolve().parent.parent/'result.json').read_text())
 sources={n:ROOT/n for n in names}
 for n,h in compiled['compiled_rtl_sha256'].items():
  key='rtl/cpu/'+n;sources.setdefault(key,ROOT/key)  # the compact unit, when the executable was built with it
  if a.historical:sources[key]=a.executable.resolve().parent.parent/'source-snapshot'/key
  assert sha(sources[key])==h,n
 assert sha(a.executable)==compiled['executable_sha256']
 for n,source in sources.items():
  dest=out/'source-snapshot'/n;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(source.read_bytes())
 rows=[]
 def case(name,delay,fn):
  d=Cpu(a.executable,delay,out/(name+'.jsonl'));r={'name':name,'waits':delay,'passed':False}
  try:r.update(fn(d) or {});r['passed']=True
  except AssertionError as e:r['error']=str(e) or 'documented behavior assertion'
  finally:d.close()
  rows.append(r)
 def shadow(d,program,event,stream,extra=()):
  r=initial(ax=0x6000,flags=0xf302 if event=='tf' else 0xf202)
  setup(d,r,program+[0xbb,0x34,0x12,0x90],extra)
  d.one();assert d.regs['ip']==len(program)
  signal(d,event)
  if event=='nmi':d.step() # latch the edge while STOP remains unrequested
  before=d.retired_count;d.step(enable=1,start=1,run=stream)
  until(d,lambda:d.output['retire'] or d.output['interrupt_taken'],run=stream)
  assert d.output['retire'] and d.retired_count==before+1,'event recognized before protected following instruction'
  assert d.regs['bx']==0x1234 and d.regs['ip']==len(program)+3
  until(d,lambda:d.output['interrupt_taken'],run=stream)
  assert word(d,d.regs['ss'],d.regs['sp'])==len(program)+3
  assert d.output['interrupt_kind']=={'nmi':2,'intr':3,'tf':1}[event]
  return {'saved_IP':len(program)+3,'following_instruction_completed':True}
 for delay in (0,1,7):
  for stream in (0,1):
   for event in ('intr','nmi','tf'):
    for sr,label in ((0,'ES'),(2,'SS'),(3,'DS')):
     for mode,program,extra in [('reg',[0x8e,0xc0|(sr<<3)],[]),('mem',[0x8e,(sr<<3)|6,0,1],[[0x20100,0],[0x20101,0x60]]),('pop',[{0:7,2:0x17,3:0x1f}[sr]],[[0x38000,0],[0x38001,0x60]])]:
      case(f'shadow-{label}-{mode}-{event}-run{stream}-wait{delay}',delay,lambda d,p=program,e=extra,v=event,s=stream:shadow(d,p,v,s,e))
 def prefixes(d,event,prefix,ip):
  r=initial(ip=ip,flags=0xf202);setup(d,r,prefix+[0xbb,0x34,0x12,0x90])
  d.step(enable=1,run=1);until(d,lambda:d.output['consumed'],run=1)
  signal(d,event);before=d.retired_count
  until(d,lambda:d.output['retire'] or d.output['interrupt_taken'],run=1)
  assert d.output['retire'] and d.regs['bx']==0x1234 and d.retired_count==before+1
  expected=(ip+len(prefix)+3)&65535;until(d,lambda:d.output['interrupt_taken'],run=1)
  assert word(d,r['ss'],d.regs['sp'])==expected
  return {'prefixes':prefix,'saved_IP':expected}
 for delay in (0,1,7):
  for event in ('intr','nmi'):
   for i,prefix in enumerate(([0x26],[0xf0,0x36],[0x26,0x3e,0x36,0x2e],[0x26]*16)):
    for ip in (0,0xfffd):case(f'prefix-atomic-{i}-{event}-{ip}-wait{delay}',delay,lambda d,v=event,p=list(prefix),ip=ip:prefixes(d,v,p,ip))
 def rep(d,event,prefix,ip):
  r=initial(ip=ip,cx=4,si=0x200,di=0x400,flags=0xf202)
  extra=[]
  for sr in ('ds','es','ss','cs'):
   extra += [[(r[sr]<<4)+0x200+i,{'ds':0x10,'es':0x20,'ss':0x30,'cs':0x40}[sr]+i] for i in range(4)]
  setup(d,r,prefix+[0xa4,0xf4],extra);d.step(enable=1,start=1)
  until(d,lambda:d.output['eu_state']==51)
  assert d.regs['cx']==3 and d.regs['si']==0x201 and d.regs['di']==0x401
  signal(d,event);enter(d)
  expected=(ip+len(prefix)-1)&65535
  assert word(d,r['ss'],d.regs['sp'])==expected,'REP savedIP must name last prefix only'
  completed=4-d.regs['cx']
  # NMI is latched on an edge. Raising it after seeing STRING_BOUNDARY
  # can allow the next complete primitive before the latch is examined.
  assert completed in (1,2) and d.regs['si']==0x200+completed and d.regs['di']==0x400+completed
  setattr(d,event,0);d.one();assert d.regs['ip']==expected
  d.one();repeats=prefix[-1] in (0xf2,0xf3)
  assert d.regs['cx']==(0 if repeats else 4-completed) and d.regs['si']==(0x204 if repeats else 0x201+completed)
  writes=[t for t in d.bus if t['kind']=='W' and 0x40400<=t['address']<0x40404]
  assert len(writes)==(4 if repeats else completed+1),'lost earlier REP must not be silently restored'
  last_seg=next((x for x in reversed(prefix) if x in (0x26,0x2e,0x36,0x3e)),0x3e)
  first={0x3e:0x10,0x26:0x20,0x36:0x30,0x2e:0x40}[last_seg]
  rest=0x10 if repeats else {0x3e:0x10,0x26:0x20,0x36:0x30,0x2e:0x40}[prefix[-1]]
  assert all(d.memory.memory[0x40400+i]==first+i for i in range(completed))
  assert d.memory.memory[0x40400+completed]==rest+completed
  return {'prefixes':prefix,'saved_IP':expected,'completed_before_acceptance':completed,'earlier_prefixes_lost':len(prefix)>1,'resumed_CX':d.regs['cx']}
 for delay in (0,1,7):
  for event in ('intr','nmi'):
   for i,prefix in enumerate(([0xf3],[0x26,0xf3],[0xf3,0x26],[0x36,0xf2],[0xf0,0x26,0xf3],[0xf3,0x26,0x36],[0xf3,0xf2],[0x2e,0xf3])):
    for ip in (0,0xffff):case(f'rep-restart-{i}-{event}-{ip}-wait{delay}',delay,lambda d,v=event,p=list(prefix),ip=ip:rep(d,v,p,ip))
 def long(d,event,program,regs,expected,withdraw=False):
  r=initial(flags=0xf202,**regs);setup(d,r,program+[0x90,0xf4]);d.step(enable=1,run=1)
  until(d,lambda:d.output['consumed'] and d.output['first'],run=1);signal(d,event);injection=d.ticks
  for _ in range(3):d.step(enable=1,run=1)
  if withdraw:setattr(d,event,0)
  until(d,lambda:d.output['retire'],run=1)
  retirement=d.ticks;assert d.regs['ip']==len(program) and not d.output['interrupt_taken']
  for n,v in expected.items():assert d.regs[n]==v,(n,d.regs[n],v)
  if withdraw and event=='intr':
   until(d,lambda:d.output['halted'],run=1);assert not any(b['kind']=='A' for b in d.bus)
   assert d.regs['sp']==r['sp'];return {'withdrawn_INTR_ignored':True}
  until(d,lambda:d.output['interrupt_taken'],run=1)
  assert word(d,r['ss'],d.regs['sp'])==len(program)
  return {'injection':injection,'retirement':retirement,'entry_complete':d.ticks,'atomic_instruction':True}
 operations=[('MUL',[0xf7,0xe3],{'ax':3,'bx':5},{'ax':15,'dx':0}),('DIV',[0xf6,0xf3],{'ax':100,'bx':3},{'ax':0x121}),('IDIV',[0xf6,0xfb],{'ax':100,'bx':3},{'ax':0x121}),('CL255',[0xd3,0xe0],{'ax':0x8001,'cx':255},{'ax':0})]
 for delay in (0,1,7):
  for event in ('intr','nmi'):
   for label,program,regs,expected in operations:
    for withdraw in (False,True):case(f'long-{label}-{event}-withdraw{withdraw}-wait{delay}',delay,lambda d,e=event,p=program,r=regs,x=expected,w=withdraw:long(d,e,p,r,x,w))
 def nested(d):
  r=initial();setup(d,r,[0xf4]);d.nmi=1;d.step();enter(d);assert d.regs['sp']==r['sp']-6
  # A second rising edge after ISR start can nest even with IF=0 and no IRET.
  d.nmi=0;d.step();d.nmi=1;d.step();enter(d)
  assert d.regs['sp']==r['sp']-12 and word(d,r['ss'],d.regs['sp'])==0x10
  assert not any(b['kind']=='A' for b in d.bus)
  return {'NMI_depth_before_IRET':2}
 def second_vector(d):
  r=initial(flags=0xf202);setup(d,r,[0x90],vector(0xff,0x6000,0x1234));d.interrupt_vector=0x11;d.intr=1
  until(d,lambda:any(b['kind']=='A' for b in d.bus))
  d.interrupt_vector=0xff;d.intr=0;until(d,lambda:d.output['interrupt_taken'])
  assert d.regs['cs']==0x6000 and d.regs['ip']==0x1234 and len([b for b in d.bus if b['kind']=='A'])==2
  return {'first_vector':0x11,'second_vector':0xff,'request_withdrawn_after_acceptance':True}
 for delay in (0,1,7):
  case(f'nmi-nested-without-iret-wait{delay}',delay,nested)
  case(f'inta-second-vector-only-wait{delay}',delay,second_vector)
 result={'schema':'pc1512-nmos-event-contrast-v1','passed':all(r['passed'] for r in rows),'cases':rows,'failures':sum(not r['passed'] for r in rows),'source_sha256':{n:sha(source) for n,source in sources.items()},'executable_sha256':sha(a.executable),'historical_RTL':a.historical,'physical_NMOS_observed':False,'total_latency_qualified':False,'VDU_SDRAM_modified':False}
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({'cases':len(rows),'failures':result['failures'],'passed':result['passed']}))
 return int(not result['passed'] and not a.diagnostic)
if __name__=='__main__':raise SystemExit(main())
