# SPDX-License-Identifier: GPL-2.0-or-later
"""Measure explicit interrupt markers; never equate an unmapped marker to silicon."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,hashlib,json
from pathlib import Path
from cpu_eu import Cpu,initial,program_ram
from cpu_eu_interrupt import vector
ROOT=Path(__file__).resolve().parents[1]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--executable',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
 a=p.parse_args();out=a.output.resolve();assert not out.exists() and out.is_relative_to((ROOT/'build').resolve());out.mkdir(parents=True)
 compiled=json.loads((a.executable.resolve().parent.parent/'result.json').read_text())
 for n,h in compiled['compiled_rtl_sha256'].items():assert sha(ROOT/'rtl/cpu'/n)==h,n
 assert sha(a.executable)==compiled['executable_sha256']
 contract=json.loads((ROOT/'verification/8086/nmos-event-contract.json').read_text());rows=[]
 for event in ('nmi','intr','tf'):
  for waits in (0,1,7):
   for odd in (0,1):
    for handler_odd in (0,1):
     name=f'{event}-wait{waits}-SPodd{odd}-handlerodd{handler_odd}';d=Cpu(a.executable,waits,out/(name+'.jsonl'))
     try:
      r=initial(sp=0x8000+odd,flags=0xf302 if event=='tf' else 0xf202);target=initial(cs=0x5000,ip=0x10+handler_odd)
      d.load(r,program_ram(r,[0x90,0x90])+vector(1,target['cs'],target['ip'])+vector(2,target['cs'],target['ip'])+vector(0x20,target['cs'],target['ip'])+program_ram(target,[0x90,0xf4]))
      for _ in range(1000):
       if d.output['phase']==0 and d.output['count']==6:break
       d.step(enable=1)
      else:raise AssertionError('CODE prefill watchdog')
      d.bus.clear();request=d.ticks
      if event=='tf':d.one()
      else:setattr(d,event,1)
      accepted=taken=handler=vector_t1=last_sample=None
      for _ in range(10000):
       old=d.output.copy();t=d.ticks;d.step(enable=1,run=1);assert not d.output['fault']
       if accepted is None and old['eu_state']==0 and d.output['eu_state']==76:accepted=t
       if d.output['interrupt_taken']:taken=t
       if d.output['consumed'] and d.output['first'] and d.regs['cs']==target['cs']:handler=t;break
      assert accepted is not None and taken is not None and handler is not None
      bus=[b for b in d.bus if b['t1']>=accepted]
      if d.pending and d.pending['t1']>=accepted:bus.append({k:v for k,v in d.pending.items() if k not in ('payload','epoch')})
      before=[b for b in bus if b['t1']<handler];acks=[b for b in before if b['kind']=='A'];reads=[b for b in before if b['kind']=='R'];writes=[b for b in before if b['kind']=='W']
      assert len(acks)==(2 if event=='intr' else 0) and len(reads)==2 and len(writes)==(6 if odd else 3)
      for b in before:
       if b['sample'] is not None:assert b['sample']-b['t1']==2+waits
       if b['t4'] is not None:assert b['t4']==b['sample']+1
      assert [b['address'] for b in reads]==[({'nmi':2,'intr':0x20,'tf':1}[event])*4+i for i in (0,2)]
      stack_samples=[b['sample'] for b in writes];assert all(x is not None for x in stack_samples)
      irq_type='single_step' if event=='tf' else event.upper();published=contract['published_processing_clocks'][irq_type]
      rows.append({'name':name,'event':event,'waits':waits,'SP_odd':odd,'handler_odd':handler_odd,'request_tick':request,'accepted_tick':accepted,'first_INTA_T1':acks[0]['t1'] if acks else None,'first_vector_T1':reads[0]['t1'],'last_stack_sample':max(stack_samples),'interrupt_taken_tick':taken,'first_handler_opcode_tick':handler,'request_to_accept':accepted-request,'accept_to_handler':handler-accepted,'accept_to_interrupt_taken':taken-accepted,'published_processing_clocks':published,'raw_difference_to_published':handler-accepted-published,'comparison':'unqualified-marker-mapping','INTA_idle_clocks':acks[1]['t1']-acks[0]['t4']-1 if acks else None,'bus':bus})
     finally:d.close()
 # Metamorphic checks rely on documented bus costs, not a fitted entry constant.
 for r in rows:
  base=next(x for x in rows if x['event']==r['event'] and x['waits']==0 and x['SP_odd']==r['SP_odd'] and x['handler_odd']==r['handler_odd'])
  assert r['accept_to_handler']-base['accept_to_handler']==r['waits']*(6+(2 if r['event']=='intr' else 0)+3*r['SP_odd'])
  even=next(x for x in rows if x['event']==r['event'] and x['waits']==r['waits'] and x['SP_odd']==0 and x['handler_odd']==r['handler_odd'])
  assert r['accept_to_handler']-even['accept_to_handler']==r['SP_odd']*(12+3*r['waits'])
 names=['rtl/cpu/palim8086_eu.sv','rtl/cpu/palim8086_biu.sv','rtl/cpu/palim8086_queue.sv','rtl/cpu/palim8086_minimal.sv','sim/cpu_eu_bridge.cpp','tools/cpu_eu.py','tools/check_cpu_nmos_event_timing.py','verification/8086/nmos-event-contract.json']
 for n in names:
  dest=out/'source-snapshot'/n;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes((ROOT/n).read_bytes())
 result={'schema':'pc1512-nmos-event-markers-v1','passed':True,'cases':rows,'source_sha256':{n:sha(ROOT/n) for n in names},'executable_sha256':sha(a.executable),'physical_NMOS_observed':False,'published_total_clocks_qualified':False,'marker_definition':'Cpu.step pre-edge tick; post-step consumed reports queue action on that edge. This internal marker is not physical QS/pin sampling.','VDU_SDRAM_modified':False}
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({'cases':len(rows),'bus_cost_checks_passed':True,'published_clocks_qualified':False,'zero_wait_even_stack':[{k:r[k] for k in ('event','accept_to_handler','published_processing_clocks','raw_difference_to_published','comparison')} for r in rows if not r['waits'] and not r['SP_odd'] and not r['handler_odd']]}))
if __name__=='__main__':main()
