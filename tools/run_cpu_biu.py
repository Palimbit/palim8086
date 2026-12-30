# SPDX-License-Identifier: GPL-2.0-or-later
"""Build/test only original CPU BIU/queue. Never includes VDU/SDRAM or a board top."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

from cpu_biu import directed, replay, stress

SOURCES = ['rtl/cpu/palim8086_biu.sv','rtl/cpu/palim8086_queue.sv','sim/cpu_biu_bridge.cpp','sim/cpu_queue_tb.sv',
           'tools/cpu_biu.py','tools/cpu_common.py','tools/cpu_transport.py','tools/run_cpu_biu.py']


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()


def run(command, output, name, timeout=180):
    start = time.monotonic()
    with (output/(name+'.log')).open('wb') as log:
        process = subprocess.run(list(map(str,command)), cwd=output, env=ENV, stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
    result = {'command':list(map(str,command)),'exit_code':process.returncode,'seconds':round(time.monotonic()-start,3),
              'log_sha256':sha(output/(name+'.log'))}
    print(name, process.returncode, flush=True)
    return result


def build(output, sources):
    command = [VL/('bin/verilator_bin.exe' if __import__('os').name=='nt' else 'bin/verilator'),'--cc','--exe','--assert','-Wall','-Wno-fatal',
               '--top-module','palim8086_biu','--Mdir','obj_dir',
               '-CFLAGS',CXXFLAGS,*sources]
    steps = [run(command,output,'verilate')]
    if not steps[-1]['exit_code']:
        steps.append(run([MAKE,'-C','obj_dir','-f','Vpalim8086_biu.mk','-j4'],output,'compile'))
    if any(s['exit_code'] for s in steps):
        raise RuntimeError('BIU build failed; inspect logs')
    return steps, output/executable('obj_dir/Vpalim8086_biu')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--corpus', type=Path)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--negative',choices=['four-byte-queue','ignore-flush','toggle-poison'])
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() or not output.is_relative_to((ROOT/'build').resolve()):
        parser.error('output must be a NEW directory under build')
    output.mkdir(parents=True)
    result = {'kind':'standalone-original-BIU-functional-simulation','source_sha256':{p:sha(ROOT/p) for p in SOURCES},
              'cpu_instructions_executed':0,'vdu_sdram_included':False,'negative':args.negative,'steps':[]}
    try:
        queue = ROOT/'rtl/cpu/palim8086_queue.sv'
        biu = ROOT/'rtl/cpu/palim8086_biu.sv'
        if args.negative == 'four-byte-queue':
            queue = output/queue.name
            queue.write_text((ROOT/'rtl/cpu/palim8086_queue.sv').read_text().replace('DEPTH = 6','DEPTH = 4'))
        if args.negative == 'ignore-flush':
            biu = output/biu.name
            biu.write_text((ROOT/'rtl/cpu/palim8086_biu.sv').read_text().replace('.flush(redirect)',".flush(1'b0)"))
        if args.negative == 'toggle-poison':
            biu = output/biu.name
            biu.write_text((ROOT/'rtl/cpu/palim8086_biu.sv').read_text().replace('fetch_poison <= 1;', 'fetch_poison <= ~fetch_poison;'))
        result['compiled_rtl_sha256'] = {biu.name:sha(biu),queue.name:sha(queue)}
        result['steps'].append(run([IV/('bin/iverilog.exe' if __import__('os').name=='nt' else 'bin/iverilog'),'-B'+str(IV/'lib/ivl'),'-g2012','-Wall',
              '-s','cpu_queue_tb','-o',output/'queue.vvp',queue,ROOT/'sim/cpu_queue_tb.sv'],output,'queue-compile'))
        if result['steps'][-1]['exit_code']: raise RuntimeError('queue compilation failed')
        result['steps'].append(run([IV/('bin/vvp.exe' if __import__('os').name=='nt' else 'bin/vvp'),'-M'+str(IV/'lib/ivl'),output/'queue.vvp'],output,'queue-test'))
        queue_log = (output/'queue-test.log').read_text()
        if args.negative == 'four-byte-queue':
            result['passed'] = result['steps'][-1]['exit_code'] != 0 and 'QUEUE capacity is not six' in queue_log
        else:
            if result['steps'][-1]['exit_code'] or 'PASS cpu_queue' not in queue_log: raise RuntimeError('queue test failed')
            steps, executable = build(output,[biu,queue,ROOT/'sim/cpu_biu_bridge.cpp'])
            result['steps'].extend(steps)
            try:
                result['directed'] = directed(executable, output/'traces')
            except AssertionError as error:
                if args.negative not in ('ignore-flush','toggle-poison'): raise
                result['expected_rejection'] = str(error)
                result['passed'] = 'BIU queue snapshot differs' in str(error)
            else:
                if args.negative: result['passed'] = False
                else:
                    result['stress'] = stress(executable)
                    if args.corpus:
                        result['sst_operand_replay'], observations = replay(executable,args.corpus,args.limit)
                        (output/'observations.jsonl').write_text(''.join(json.dumps(o)+'\n' for o in observations))
                    result['passed'] = not result.get('sst_operand_replay',{}).get('failures',[])
            result['executable_sha256'] = sha(executable)
    except Exception as error:
        result['passed'] = False
        result['error'] = repr(error)
        raise
    finally:
        (output/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'passed':result['passed'],'negative':args.negative,
                      'directed':len(result.get('directed',[])),'replay':result.get('sst_operand_replay')},indent=2))
    return 0 if result['passed'] else 1


if __name__ == '__main__': raise SystemExit(main())
