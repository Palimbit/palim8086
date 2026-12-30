# SPDX-License-Identifier: GPL-2.0-or-later
"""Full selected-file functional conformance, independently of timing claims."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,gzip,hashlib,json
from pathlib import Path
from cpu_common import load_cases,request,compare
from cpu_eu import Cpu
ROOT=Path(__file__).resolve().parents[1]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--executable',required=True,type=Path);p.add_argument('--corpus',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
 p.add_argument('--opcodes',required=True);p.add_argument('--limit',type=int,default=2000);p.add_argument('--latencies',default='0')
 a=p.parse_args();out=a.output.resolve();assert not out.exists() and out.is_relative_to((ROOT/'build').resolve());out.mkdir(parents=True)
 ops=a.opcodes.split(',');assert len(ops)==len(set(ops)) and ops and 1<=a.limit<=2000
 compiled=json.loads((a.executable.resolve().parent.parent/'result.json').read_text())
 for n,h in compiled['compiled_rtl_sha256'].items():assert sha(ROOT/'rtl/cpu'/n)==h,n
 assert sha(a.executable)==compiled['executable_sha256']
 names=['rtl/cpu/palim8086_eu.sv','rtl/cpu/palim8086_biu.sv','rtl/cpu/palim8086_minimal.sv','rtl/cpu/palim8086_queue.sv','sim/cpu_eu_bridge.cpp','tools/cpu_common.py','tools/cpu_eu.py','tools/cpu_transport.py','tools/run_cpu_isa_suite.py','verification/8086/isa-extension-selection.json','verification/8086/sources.json']
 hashes={n:sha(ROOT/n) for n in names};rows=[];failures=[]
 with gzip.open(out/'observations.jsonl.gz','wt',encoding='utf-8') as log:
  for latency in map(int,a.latencies.split(',')):
   d=Cpu(a.executable,latency)
   try:
    for op in ops:
     cases=load_cases(a.corpus,a.limit,[op]);assert len(cases)==a.limit
     assert [c['source']['test_num'] for c in cases]==list(range(a.limit))
     row={'opcode':op,'latency':latency,'cases':0,'passed':0,'undefined_flag_spill_cases':0}
     for c in cases:
      x=request(c);d.load(x['initial']['regs'],x['initial']['ram']);d.one()
      o=d.observation(c);r=compare(c,o)
      ok=all(r['layers'][k]['status']=='pass' for k in ('architecture','operand_bytes'))
      row['cases']+=1;row['passed']+=ok;row['undefined_flag_spill_cases']+=bool(c['expected']['undefined_flag_spill_masks'])
      log.write(json.dumps(o)+'\n')
      if not ok and len(failures)<20:failures.append({'case':c,'actual':o,'comparison':r})
     log.flush();rows.append(row);print(json.dumps(row),flush=True)
   finally:d.close()
 for n,h in hashes.items():assert sha(ROOT/n)==h,n
 r={'passed':all(x['cases']==x['passed'] for x in rows),'rows':rows,'failures':failures,'cases':sum(x['cases'] for x in rows),'source_sha256':hashes,'executable_sha256':sha(a.executable),'observations_sha256':sha(out/'observations.jsonl.gz'),'queue_mode':'cold RAM fetch','layers':['architecture','operand_bytes'],'timing_claimed':False,'undefined_FLAGS_stack_mask':'DIV/IDIV or AAM divide-error only; arithmetic bits undefined, address/order/control bits exact','VDU_SDRAM_modified':False}
 (out/'result.json').write_text(json.dumps(r,indent=2)+'\n');return int(not r['passed'])
if __name__=='__main__':raise SystemExit(main())
