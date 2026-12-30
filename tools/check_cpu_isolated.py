# SPDX-License-Identifier: GPL-2.0-or-later
"""CPU-only mixed-program and shared SST checks; no VDU/SDRAM or board."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,gzip,hashlib,json,subprocess,time
from pathlib import Path
from collections import Counter
from cpu_common import load_cases
from cpu_coremach import verify_source
from cpu_isolated import directed_cases,execute as run_cases,check_directed,sst_case,sst_compare,program,reference_program,check_program,minimize_failure
from run_cpu_eu import ROOT
import reference_lockstep

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--executable',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
 p.add_argument('--corpus',type=Path);p.add_argument('--sst-limit',type=int,default=4);p.add_argument('--seeds',default='0,1,2,3');p.add_argument('--blocks',type=int,default=128)
 p.add_argument('--reference',type=Path,default=ROOT/'build/cpu-common/pinned-build/reference-vector-runner.exe')
 p.add_argument('--reference-source',type=Path,default=ROOT/'build/cpu-common/coremach-reference-source')
 p.add_argument('--only',choices=['directed','programs','sst','all'],default='all');a=p.parse_args()
 out=a.output.resolve()
 if out.exists() or not out.is_relative_to((ROOT/'build').resolve()):p.error('new output under build/ required')
 if not 1<=a.sst_limit<=2000 or not 1<=a.blocks<=2048:p.error('invalid case limits')
 out.mkdir(parents=True);names=['tools/cpu_isolated.py','tools/check_cpu_isolated.py','tools/cpu_common.py','tools/cpu_coremach.py','tools/cpu_eu.py','verification/8086/sources.json']
 summary={'schema':'pc1512-isolated-cpu-checks-v1','source_sha256':{n:sha(ROOT/n) for n in names},'executable_sha256':sha(a.executable),
   'physical_NMOS_observed':False,'VDU_SDRAM_modified':False,'production_CPU_selected':False,
   'directed':[],'programs':[],'sst':[],'errors':[]}
 # An executable built with run_cpu_isolated.py --reference stops at the first
 # difference; say so in result.json, where a crash would look the same.
 lockstep=reference_lockstep.build_folder(a.executable)
 if lockstep:
  if reference_lockstep.difference_seen(lockstep):p.error('the build folder already holds a difference; build again')
  summary['lockstep_reference']={'difference_seen':False}
 def execute(executable_path,cases):
  try:return run_cases(executable_path,cases)
  except RuntimeError as error:
   if lockstep:
    summary['lockstep_reference']['difference_seen']=reference_lockstep.difference_seen(lockstep)
    summary['errors'].append({'group':'lockstep','id':cases[0]['id'],'errors':[str(error)[-400:]]});summary['passed']=False
    (out/'result.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')
   raise
 observed_records=[]
 if a.only in ('directed','all'):
  cases=directed_cases();observations=execute(a.executable,cases)
  for case,observation in zip(cases,observations):
   errors=check_directed(case,observation);summary['directed'].append({'id':case['id'],'errors':errors,'passed':not errors})
   observed_records.append({'kind':'directed','case':case,'actual':observation,'errors':errors})
  print('directed',len(cases),'failures',sum(not c['passed'] for c in summary['directed']),flush=True)
 if a.only in ('programs','all'):
  sources=verify_source(a.reference_source)
  subject=json.loads((ROOT/'build/cpu-common/coremach-reference.subject.json').read_text(encoding='utf-8'))
  if sha(a.reference)!=subject['runner_sha256']:raise ValueError('runner does not match registered/scanned reference build')
  summary['reference']={'commit':'2000735976cd1ec569be7fa00b05b71ca9c7e143','executable_sha256':sha(a.reference),'source_sha256':sources,
   'role':'8088 functional differential only; cold queue per instruction, persistent RAM; no timing/prefetch/undefined-flags equivalence'}
  for seed in map(int,a.seeds.split(',')):
   case=program(seed,a.blocks);expected=reference_program(a.reference,case)
   for delay,async_mode in ((0,0),(1,1),(7,0)):
    trial=dict(case,id=f"{case['id']}-w{delay}-a{async_mode}",delay=delay,query=[a for a,_ in expected['ram']],**{'async':async_mode})
    actual=execute(a.executable,[trial])[0];errors=check_program(case,expected,actual)
    record={'id':trial['id'],'seed':seed,'blocks':len(case['blocks']),'instructions':len(expected['states']),'errors':errors,'passed':not errors}
    if errors:
     def reproduces(blocks):
      candidate=program(seed,blocks=blocks);want=reference_program(a.reference,candidate)
      candidate.update(delay=delay,query=[a for a,_ in want['ram']],**{'async':async_mode})
      got=execute(a.executable,[candidate])[0]
      return bool(check_program(candidate,want,got))
     reduced=minimize_failure(case['blocks'],reproduces)
     reduced_case=program(seed,blocks=reduced['blocks']);want=reference_program(a.reference,reduced_case)
     reduced_case.update(delay=delay,query=[a for a,_ in want['ram']],**{'async':async_mode})
     got=execute(a.executable,[reduced_case])[0];reduced_errors=check_program(reduced_case,want,got)
     assert reduced_errors
     (out/(trial['id']+'-reduced.json')).write_text(json.dumps({'reduction':reduced,'case':reduced_case,'expected':want,'actual':got,'errors':reduced_errors},indent=2)+'\n',encoding='utf-8')
     record['reduced_blocks']=len(reduced['blocks'])
    summary['programs'].append(record);observed_records.append({'kind':'program','case':trial,'expected':expected,'actual':actual,'errors':errors})
    print(trial['id'],record['instructions'],'fail' if errors else 'pass',errors[:1],flush=True)
 if a.only in ('sst','all'):
  if a.corpus is None:p.error('--corpus required for SST')
  selection=json.loads((ROOT/'verification/8086/timing-full-selection.json').read_text(encoding='utf-8'))
  opcodes=[op for group in selection.values() for op in group]
  for index in range(0,len(opcodes),16):
   cases=load_cases(a.corpus,a.sst_limit,opcodes[index:index+16]);requests=[sst_case(case) for case in cases]
   actual=execute(a.executable,requests)
   for case,got in zip(cases,actual):
    comparison=sst_compare(case,got);failed=[name for name,layer in comparison['layers'].items() if layer['status']=='fail']
    summary['sst'].append({'id':case['id'],'opcode':case['source']['opcode'],'failed_layers':failed,'passed':not failed})
    observed_records.append({'kind':'sst','case_id':case['id'],'actual':got,'comparison':comparison})
   print('SST files',min(index+16,len(opcodes)),'cases',len(summary['sst']),'failures',sum(not r['passed'] for r in summary['sst']),flush=True)
 for group in ('directed','programs','sst'):
  summary['errors'].extend({'group':group,'id':r['id'],'errors':r.get('errors',r.get('failed_layers'))} for r in summary[group] if not r['passed'])
 summary['passed']=not summary['errors']
 with (out/'observations.jsonl.gz').open('wb') as stream:
  with gzip.GzipFile(filename='',mode='wb',fileobj=stream,mtime=0) as zipped:
   for record in observed_records:zipped.write((json.dumps(record,separators=(',',':'))+'\n').encode('utf-8'))
 summary['observations_sha256']=sha(out/'observations.jsonl.gz')
 (out/'result.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')
 print('passed',summary['passed'],'errors',len(summary['errors']),flush=True)
 return int(not summary['passed'])
if __name__=='__main__':raise SystemExit(main())
