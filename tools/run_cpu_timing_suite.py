# SPDX-License-Identifier: GPL-2.0-or-later
"""Stream candidate-independent timing comparisons across implemented SST files."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,hashlib,json,gzip,io
from contextlib import ExitStack
from collections import Counter
from pathlib import Path
from cpu_common import load_cases
from cpu_eu import Cpu
from cpu_eu_timing import capture

ROOT=Path(__file__).resolve().parents[1]
SOURCES=['rtl/cpu/palim8086_eu.sv','rtl/cpu/palim8086_biu.sv',
         'rtl/cpu/palim8086_queue.sv','rtl/cpu/palim8086_minimal.sv',
         'sim/cpu_eu_bridge.cpp','tools/cpu_eu_timing.py','tools/cpu_eu.py',
         'tools/cpu_common.py','tools/run_cpu_timing_suite.py',
         'verification/8086/sources.json','verification/8086/timing-implemented-selection.json',
         'verification/8086/timing-full-selection.json']
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--executable',required=True,type=Path);p.add_argument('--corpus',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path);p.add_argument('--limit',type=int,default=20)
    p.add_argument('--skip',type=int,default=0);p.add_argument('--opcodes')
    p.add_argument('--allow-mismatch',action='store_true',help='diagnostic report; failures remain visible')
    p.add_argument('--gzip-observations',action='store_true',help='retain every observation with deterministic lossless gzip')
    a=p.parse_args();out=a.output.resolve()
    if a.limit<1 or a.skip<0 or a.limit+a.skip>2000:p.error('invalid selection')
    assert not out.exists() and out.is_relative_to((ROOT/'build').resolve());out.mkdir(parents=True)
    selection=json.loads((ROOT/'verification/8086/timing-implemented-selection.json').read_text())
    opcodes=a.opcodes.split(',') if a.opcodes else list(dict.fromkeys(op for group in selection.values() for op in group))
    assert opcodes and len(set(opcodes))==len(opcodes),'empty or duplicate opcode selection'
    compiled=json.loads((a.executable.resolve().parent.parent/'result.json').read_text())
    for name,digest in compiled['compiled_rtl_sha256'].items():assert sha(ROOT/'rtl/cpu'/name)==digest,name
    assert sha(a.executable)==compiled['executable_sha256']
    sources={name:sha(ROOT/name) for name in SOURCES}
    for name in SOURCES:
        target=out/'source-snapshot'/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes((ROOT/name).read_bytes())
    results=[]
    observation=out/('observations.jsonl.gz' if a.gzip_observations else 'observations.jsonl')
    raw_hash=hashlib.sha256()
    with ExitStack() as stack:
        if a.gzip_observations:
            raw=stack.enter_context(observation.open('wb'))
            zipped=stack.enter_context(gzip.GzipFile(filename='',fileobj=raw,mode='wb',compresslevel=3,mtime=0))
            stream=stack.enter_context(io.TextIOWrapper(zipped,encoding='utf-8',newline='\n'))
        else:stream=stack.enter_context(observation.open('w',encoding='utf-8',newline='\n'))
        for opcode in opcodes:
            cpu=Cpu(a.executable,0);counts=Counter()
            try:
                cases=load_cases(a.corpus,a.skip+a.limit,[opcode])[a.skip:]
                assert len(cases)==a.limit,(opcode,'incomplete corpus',len(cases),a.limit)
                assert [int(c['id'].rsplit('/',1)[1]) for c in cases]==list(range(a.skip,a.skip+a.limit))
                for case in cases:
                    try:
                        r=capture(a.executable,case,cpu)
                        for layer in ('architecture','operand_bytes','bus_cycles','queue_reads'):
                            counts[layer]+=r['comparison']['layers'][layer]['status']=='pass'
                        counts['QS_clocks']+=r['QS_clocks_equal']
                        counts['duration']+=r['rtl_clocks']==r['SST_clocks']
                        counts['exact']+=all(r['comparison']['layers'][k]['status']=='pass' for k in
                            ('architecture','operand_bytes','bus_cycles','queue_reads')) and r['QS_clocks_equal'] and r['rtl_clocks']==r['SST_clocks']
                    except Exception as error:
                        r={'id':case['id'],'error':repr(error)};counts['errors']+=1
                    line=json.dumps(r)+'\n';stream.write(line);raw_hash.update(line.encode('utf-8'));counts['cases']+=1
            finally:cpu.close()
            stream.flush();item={'opcode':opcode,**dict(counts)};results.append(item)
            print(json.dumps(item),flush=True)
    total={k:sum(r.get(k,0) for r in results) for k in
           ('cases','errors','architecture','operand_bytes','bus_cycles','queue_reads','QS_clocks','duration','exact')}
    summary={'schema':'pc1512-implemented-cpu-temporal-suite-v1','opcodes':results,'totals':total,
        'records_per_opcode':a.limit,'skip_per_opcode':a.skip,'executable_sha256':sha(a.executable),
        'source_sha256':sources,'observations_sha256':sha(observation),
        'observations_file':observation.name,'observations_uncompressed_sha256':raw_hash.hexdigest(),
        'expected_cases':len(opcodes)*a.limit,
        'passed':total['cases']==total['exact']==len(opcodes)*a.limit,'Intel_physical_timing_qualified':False,
        'VDU_SDRAM_modified':False}
    (out/'result.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(total),flush=True)
    return int(not a.allow_mismatch and not summary['passed'])


if __name__=='__main__':raise SystemExit(main())
