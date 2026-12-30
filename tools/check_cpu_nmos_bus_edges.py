# SPDX-License-Identifier: GPL-2.0-or-later
"""Interrupt arrival/drain and reset cancellation across real common-bank cycles."""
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
 for wait in (0,1,7):
  for phase in (0,1,2,3,4,5):
   if phase==4 and wait==0:continue
   for event in ('intr','nmi'):
    for odd in (0,1):
     for handler_odd in (0,1):
      name=f'{event}-phase{phase}-w{wait}-SP{odd}-ISR{handler_odd}';d=Cpu(a.executable,wait,out/(name+'.jsonl'))
      try:
       r=initial(sp=odd,flags=0xf202);target=initial(cs=0x5000,ip=0xffff if handler_odd else 0x10)
       d.load(r,program_ram(r,[0x90]*16)+vector(2,target['cs'],target['ip'])+vector(0x20,target['cs'],target['ip'])+program_ram(target,[0x90,0xf4]))
       for _ in range(1000):
        if d.output['phase']==phase:break
        d.step(enable=1)
       else:raise AssertionError('arrival phase watchdog')
       request=d.ticks;setattr(d,event,1);d.step(enable=1)
       accepted=taken=handler=None
       for _ in range(10000):
        old=d.output.copy();t=d.ticks;d.step(enable=1,run=1)
        assert not d.output['fault']
        if old['eu_state']==0 and d.output['eu_state']==76 and accepted is None:accepted=t
        if d.output['interrupt_taken']:assert taken is None;taken=t
        if d.output['consumed'] and d.output['first'] and d.regs['cs']==target['cs']:
         assert d.output['consumed_byte']==0x90;handler=t;break
       assert None not in (accepted,taken,handler)
       entry=[b for b in d.bus if b['kind']!='C' and b['t1']>=accepted]
       assert len([b for b in entry if b['kind']=='A'])==(2 if event=='intr' else 0)
       if event=='intr':
        ack=[b for b in entry if b['kind']=='A']
        assert not any(b['kind']=='C' and ack[0]['t1']<b['t1']<ack[1]['t4'] for b in d.bus),'CODE fetch inside INTA pair'
        assert ack[1]['t1']-ack[0]['t4']-1==3,'prototype typical INTA gap changed'
       assert [b['address'] for b in entry if b['kind']=='R']==[({'intr':0x20,'nmi':2}[event])*4+i for i in (0,2)]
       in_flight=[b for b in d.bus if b['kind']=='C' and b['t1']<accepted and b['t4']>=accepted]
       assert all(b['t4']<entry[0]['t1'] for b in in_flight),'interrupt overwrote a committed CODE cycle'
       assert d.regs['sp']==(r['sp']-6)&65535
       assert [word(d,r['ss'],(d.regs['sp']+i)&65535) for i in (0,2,4)]==[0,r['cs'],r['flags']]
       assert not(d.regs['flags']&0x300)
       rows.append({'name':name,'passed':True,'request_tick':request,'accept_tick':accepted,'interrupt_taken_tick':taken,'handler_opcode_tick':handler,'accept_to_handler':handler-accepted,'drained_CODE_cycles':len(in_flight),'bus':d.bus,'published_clock_equivalence':False})
      except AssertionError as e:rows.append({'name':name,'passed':False,'error':str(e)})
      finally:d.close()
  for state in (1,39,41,35,37,26):
   name=f'reset-state{state}-w{wait}';d=Cpu(a.executable,wait,out/(name+'.jsonl'))
   try:
    r=initial(flags=0xf202);d.load(r,program_ram(r,[0x90]*16)+vector(0x20)+program_ram(initial(cs=0x5000,ip=0x10),[0x90])+[[0xffff0,0xf4]])
    if state==1:d.step(enable=1,start=1)
    else:d.intr=1
    until(d,lambda:d.output['eu_state']==state)
    memory=bytes(d.memory.memory);d.step(reset=1);d.intr=d.nmi=0
    assert d.output['count']==0 and d.output['phase']==0 and d.output['idle'] and not d.output['interrupt_taken']
    assert d.regs['cs']==65535 and d.regs['ip']==0 and d.regs['flags']==0xf002
    d.step();d.one();assert d.output['halted'] and d.regs['ip']==1 and d.regs['cs']==65535
    assert bytes(d.memory.memory)==memory,'cancelled write reappeared after reset'
    rows.append({'name':name,'passed':True,'reset_vector':0xffff0,'old_transactions_cancelled':True})
   except AssertionError as e:rows.append({'name':name,'passed':False,'error':str(e)})
   finally:d.close()
 names=RTL+['tools/check_cpu_nmos_bus_edges.py','tools/cpu_eu.py','tools/check_cpu_nmos_events.py','sim/cpu_eu_bridge.cpp']
 paths.update({n:ROOT/n for n in names if n not in paths})
 for n,q in paths.items():
  dest=out/'source-snapshot'/n;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(q.read_bytes())
 result={'passed':all(x['passed'] for x in rows),'failures':sum(not x['passed'] for x in rows),'cases':rows,'source_sha256':{n:sha(q) for n,q in paths.items()},'executable_sha256':sha(a.executable),'physical_NMOS_observed':False,'published_clock_equivalence':False,'historical_RTL':a.historical}
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({'passed':result['passed'],'cases':len(rows),'failures':result['failures']}))
 return int(not result['passed'] and not a.diagnostic)
if __name__=='__main__':raise SystemExit(main())
