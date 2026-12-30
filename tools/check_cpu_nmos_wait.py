# SPDX-License-Identifier: GPL-2.0-or-later
"""Sweep TEST/INTR/NMI arrival across the documented five-clock WAIT poll."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,hashlib,json
from pathlib import Path
from cpu_eu import Cpu,initial,program_ram
from cpu_eu_interrupt import vector
from check_cpu_nmos_events import until,word
ROOT=Path(__file__).resolve().parents[1]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--executable',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
 p.add_argument('--historical',action='store_true');p.add_argument('--diagnostic',action='store_true')
 a=p.parse_args();out=a.output.resolve();assert not out.exists() and out.is_relative_to((ROOT/'build').resolve());out.mkdir(parents=True)
 names=['rtl/cpu/palim8086_eu.sv','rtl/cpu/palim8086_biu.sv','rtl/cpu/palim8086_queue.sv','rtl/cpu/palim8086_minimal.sv','sim/cpu_eu_bridge.cpp','tools/cpu_eu.py','tools/check_cpu_nmos_events.py','tools/check_cpu_nmos_wait.py','verification/8086/nmos-event-contract.json']
 sources={n:ROOT/n for n in names};compiled=json.loads((a.executable.resolve().parent.parent/'result.json').read_text())
 for n,h in compiled['compiled_rtl_sha256'].items():
  key='rtl/cpu/'+n;sources.setdefault(key,ROOT/key)  # the compact unit, when the executable was built with it
  if a.historical:sources[key]=a.executable.resolve().parent.parent/'source-snapshot'/key
  assert sha(sources[key])==h,n
 assert sha(a.executable)==compiled['executable_sha256']
 for n,source in sources.items():
  dest=out/'source-snapshot'/n;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(source.read_bytes())
 rows=[]
 for delay in (0,1,7):
  for run in (0,1):
   for prefix in ([],[0x26]):
    for event in ('test','intr','nmi'):
     for phase in range(5):
      name=f'{event}-phase{phase}-prefix{len(prefix)}-run{run}-wait{delay}';d=Cpu(a.executable,delay,out/(name+'.jsonl'));row={'name':name,'passed':False}
      try:
       r=initial(flags=0xf202);d.load(r,program_ram(r,prefix+[0x9b,0x90])+vector(2)+vector(0x20)+program_ram(initial(cs=0x5000,ip=0x10),[0xf4]))
       d.test_busy=1;d.step(enable=1,start=1,run=run);until(d,lambda:d.output['eu_state']==74,run=run)
       origin=d.ticks;polls=[origin];d.step(enable=1,run=run)
       for _ in range(phase):
        if d.output['eu_state']==74:polls.append(d.ticks)
        d.step(enable=1,run=run)
       request=d.ticks
       if event=='test':d.test_busy=0
       else:setattr(d,event,1)
       accepted=None
       for _ in range(2000):
        old=d.output['eu_state'];t=d.ticks
        if old==74:polls.append(t)
        d.step(enable=1,run=run)
        if old==74 and d.output['eu_state'] in (57,76,79) and accepted is None:accepted=t
        if d.output['retire'] or d.output['interrupt_taken']:break
       else:raise AssertionError('WAIT event watchdog')
       assert accepted is not None
       assert all(b-a==5 for a,b in zip(polls,polls[1:])),'busy WAIT must sample TEST/events every5clocks'
       expected=origin+(10 if event=='nmi' and phase==4 else 5)
       assert accepted==expected,('recognition poll',accepted,expected)
       if event=='test':assert d.output['retire'] and d.regs['ip']==len(prefix)+1 and d.retired_count==1
       else:
        assert d.output['interrupt_taken'] and d.retired_count==0 and word(d,r['ss'],d.regs['sp'])==r['ip']
        assert d.output['interrupt_kind']==(2 if event=='nmi' else 3)
       row.update(passed=True,origin=origin,request_tick=request,polls=polls,recognition_tick=accepted,request_to_recognition=accepted-request,saved_IP=word(d,r['ss'],d.regs['sp']) if event!='test' else None)
      except AssertionError as e:row['error']=str(e)
      finally:d.close()
      rows.append(row)
 result={'passed':all(r['passed'] for r in rows),'cases':rows,'failures':sum(not r['passed'] for r in rows),'source_sha256':{n:sha(source) for n,source in sources.items()},'executable_sha256':sha(a.executable),'historical_RTL':a.historical,'physical_NMOS_observed':False,'pin_aperture_qualified':False,'VDU_SDRAM_modified':False}
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({'cases':len(rows),'passed':result['passed'],'failures':result['failures']}))
 return int(not result['passed'] and not a.diagnostic)
if __name__=='__main__':raise SystemExit(main())
