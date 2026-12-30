# SPDX-License-Identifier: GPL-2.0-or-later
"""Common-bank NMOS edge programs; silicon provenance remains explicit."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,hashlib,json
from pathlib import Path
from cpu_eu import Cpu,initial,program_ram
from cpu_eu_interrupt import vector
from check_cpu_nmos_events import until,word
from run_cpu_eu import ROOT,RTL

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--executable',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
 p.add_argument('--historical',action='store_true');p.add_argument('--diagnostic',action='store_true');a=p.parse_args()
 out=a.output.resolve();assert not out.exists() and out.is_relative_to((ROOT/'build').resolve());out.mkdir(parents=True);rows=[]
 compiled=json.loads((a.executable.resolve().parent.parent/'result.json').read_text())
 paths={n:(a.executable.resolve().parent.parent/'source-snapshot'/n if a.historical else ROOT/n) for n in RTL}
 # An executable built with --execution-unit also compiled the compact unit.
 for n in compiled['compiled_rtl_sha256']:paths.setdefault('rtl/cpu/'+n,a.executable.resolve().parent.parent/'source-snapshot/rtl/cpu'/n if a.historical else ROOT/'rtl/cpu'/n)
 assert all(sha(paths['rtl/cpu/'+n])==h for n,h in compiled['compiled_rtl_sha256'].items())
 assert sha(a.executable)==compiled['executable_sha256']
 def check(name,wait,fn):
  d=Cpu(a.executable,wait,out/(name+'.jsonl'));row={'name':name,'passed':False}
  try:row.update(fn(d));row['passed']=True
  except AssertionError as e:row['error']=str(e)
  finally:d.close()
  rows.append(row)
 def wait_refetch(d,event,prefix,stream,odd):
  r=initial(ip=odd,flags=0xf202);target=initial(cs=0x5000,ip=0x10)
  d.load(r,program_ram(r,prefix+[0x9b,0x90])+vector(2)+vector(0x20)+program_ram(target,[0xcf]))
  d.test_busy=1;d.step(enable=1,start=1,run=stream);until(d,lambda:d.output['eu_state']==74,run=stream)
  request=d.ticks;setattr(d,event,1);until(d,lambda:d.output['interrupt_taken'],run=stream)
  reads=[b for b in d.bus if b['kind'] in ('R','A') and b['t1']>=request];assert reads
  restart=(r['cs']*16+r['ip'])&0xfffff
  fetch=[b for b in d.bus if b['kind']=='C' and request<=b['t1']<reads[0]['t1'] and b['address']==restart]
  assert fetch,'missing real extra WAIT CODE fetch before interrupt entry'
  assert word(d,r['ss'],d.regs['sp'])==r['ip'] and d.retired_count==0
  d.intr=d.nmi=0;d.test_busy=0;d.one();assert d.regs['cs']==r['cs'] and d.regs['ip']==r['ip']
  d.one();assert d.output['retire'] and d.regs['ip']==r['ip']+len(prefix)+1
  return {'extra_CODE_T1':fetch[0]['t1'],'first_entry_bus_T1':reads[0]['t1'],'IRET_reexecutes_WAIT':True}
 def cs_alias(d,form,odd):
  code={'pop':[0x0f],'reg':[0x8e,0xc8],'reg-alias':[0x8e,0xe8],'mem':[0x8e,0x0e,0,1],'mem-alias':[0x8e,0x2e,0,1]}[form]
  r=initial(ax=0x6000,ip=odd);new=initial(cs=0x6000,ip=0)
  extra=[[0x38000,0],[0x38001,0x60],[0x20100,0],[0x20101,0x60]]
  d.load(r,program_ram(r,code+[0xbb,0x34,0x12]+[0x90]*32)+program_ram(new,[0x90]*80)+extra)
  for _ in range(1000):
   if d.output['phase']==0 and d.output['count']==6-odd:break
   d.step(enable=1)
  else:raise AssertionError('prefill watchdog')
  d.bus.clear();d.trace.clear();d.one();assert not d.output['fault'],'CS alias rejected'
  assert d.regs['cs']==0x6000 and d.output['code_cs']==0x6000 and d.regs['ip']==odd+len(code)
  assert d.regs['sp']==r['sp']+(2 if form=='pop' else 0)
  assert not any(t['output']['redirect'] for t in d.trace),'CS load incorrectly flushed queue'
  d.one();assert d.regs['bx']==0x1234,'queued old-CS instructions were discarded'
  for _ in range(10):d.one();assert not d.output['fault']
  assert any(b['kind']=='C' and 0x60000<=b['address']<0x60080 for b in d.bus),'future fetches use stale CS'
  return {'CS':0x6000,'queue_preserved':True,'future_CODE_uses_new_CS':True}
 def tf_wait(d,shadow):
  r=initial(ax=0x6000,flags=0xf302);code=([0x8e,0xc0] if shadow else [])+[0x9b,0x90]
  d.load(r,program_ram(r,code)+vector(1)+program_ram(initial(cs=0x5000,ip=0x10),[0xf4]))
  if shadow:d.one()
  d.test_busy=1;d.step(enable=1,start=1);until(d,lambda:d.output['eu_state']==74)
  before=d.regs['sp']
  for _ in range(30):d.step(enable=1);assert d.regs['sp']==before and not d.output['interrupt_taken']
  d.test_busy=0;until(d,lambda:d.output['retire']);until(d,lambda:d.output['interrupt_taken'])
  assert d.output['interrupt_kind']==1 and word(d,r['ss'],d.regs['sp'])==len(code)-1
  return {'busy_WAIT_does_not_self_trap':True,'completed_WAIT_traps':True}
 def shadow_poll(d,kind,event):
  r=initial(ax=0x4000,cx=3,si=0x100,di=0x200,flags=0xf302 if event=='tf' else 0xf202)
  tail=[0x9b,0x90] if kind=='wait' else [0xf3,0xa4,0x90]
  d.load(r,program_ram(r,[0x8e,0xc0]+tail)+vector(1)+vector(2)+vector(0x20)+[[0x20100,0x11],[0x20101,0x22],[0x20102,0x33]]+program_ram(initial(cs=0x5000,ip=0x10),[0xf4]))
  d.one()
  if event!='tf':setattr(d,event,1)
  d.test_busy=1;d.step(enable=1,start=1)
  until(d,lambda:d.output['interrupt_taken'])
  assert d.output['interrupt_kind']==({'nmi':2,'intr':3,'tf':1}[event])
  assert word(d,r['ss'],d.regs['sp'])==2
  if kind=='rep':assert d.regs['cx']==2 and d.regs['si']==0x101 and d.regs['di']==0x201
  return {'following_instruction_entered_before_event':True,'primitive_poll_is_interruptible':True}
 for wait in (0,1,7):
  for event in ('nmi','intr'):
   for prefix in ([],[0x26],[0xf0,0x36]):
    for stream in (0,1):
     for odd in (0,1):check(f'WAIT-refetch-{event}-p{len(prefix)}-run{stream}-odd{odd}-w{wait}',wait,lambda d:wait_refetch(d,event,prefix,stream,odd))
  for form in ('pop','reg','reg-alias','mem','mem-alias'):
   for odd in (0,1):check(f'CS-{form}-odd{odd}-w{wait}',wait,lambda d:cs_alias(d,form,odd))
  for shadow in (0,1):check(f'TF-WAIT-shadow{shadow}-w{wait}',wait,lambda d:tf_wait(d,shadow))
  for kind in ('wait','rep'):
   for event in ('nmi','intr'):check(f'shadow-{kind}-{event}-w{wait}',wait,lambda d:shadow_poll(d,kind,event))
  check(f'shadow-rep-tf-w{wait}',wait,lambda d:shadow_poll(d,'rep','tf'))
 names=['tools/check_cpu_nmos_closure.py','tools/cpu_eu.py','tools/check_cpu_nmos_events.py','sim/cpu_eu_bridge.cpp']
 paths.update({n:ROOT/n for n in names})
 for n,q in paths.items():
  dest=out/'source-snapshot'/n;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(q.read_bytes())
 result={'passed':all(x['passed'] for x in rows),'cases':rows,'failures':sum(not x['passed'] for x in rows),'source_sha256':{n:sha(q) for n,q in paths.items()},'executable_sha256':sha(a.executable),'historical_RTL':a.historical,'physical_NMOS_observed':False}
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8');print(json.dumps({'passed':result['passed'],'cases':len(rows),'failures':result['failures']}))
 return int(not result['passed'] and not a.diagnostic)
if __name__=='__main__':raise SystemExit(main())
