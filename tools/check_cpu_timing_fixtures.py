# SPDX-License-Identifier: GPL-2.0-or-later
"""Regression for real instruction tails, NOP code fill and reusable CPU reset."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse, hashlib, json
from pathlib import Path
from cpu_common import load_cases
from cpu_eu import Cpu
from cpu_eu_timing import capture


class MissingTail(Cpu):
    """Deliberately reproduce the old fixture defect without changing RTL."""
    def step(self, **inputs):
        if self.code_fill is not None:
            self.code_passthrough.clear()
        return super().step(**inputs)


class MissingQueueImage(Cpu):
    """Reproduce the old RAM/initial-queue alias defect."""
    def step(self, **inputs):
        self.code_prefill.clear()
        return super().step(**inputs)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--executable', required=True, type=Path)
    p.add_argument('--corpus', required=True, type=Path)
    p.add_argument('--output', required=True, type=Path)
    a=p.parse_args()
    assert not a.output.exists()
    a.output.mkdir(parents=True)
    records=[]
    cpu=Cpu(a.executable, 0)
    try:
        # A short instruction following a long one must get a fresh RAM prefill.
        for op, index in [('C7',2),('B0',0),('B8',0),('C7',2),('B0',0),
                          ('33',1510),('B0',0),('A5',756),('B0',0)]:
            case=load_cases(a.corpus,index+1,[op])[index]
            r=capture(a.executable,case,cpu)
            assert all(r['comparison']['layers'][k]['status']=='pass' for k in
                       ('architecture','operand_bytes','bus_cycles','queue_reads'))
            assert r['QS_clocks_equal'] and r['rtl_clocks']==r['SST_clocks']
            records.append(r)
    finally:
        cpu.close()
    cpu=MissingQueueImage(a.executable,0)
    try:
        alias_errors=[]
        for op,index in [('33',1510),('A5',756)]:
            case=load_cases(a.corpus,index+1,[op])[index]
            try:
                capture(a.executable,case,cpu)
            except AssertionError as error:
                assert 'initial queue' in str(error)
                alias_errors.append({'id':case['id'],'error':str(error)})
            else:raise AssertionError('missing queue image was not detected')
    finally:
        cpu.close()
    cpu=MissingTail(a.executable,0)
    try:
        case=load_cases(a.corpus,3,['C7'])[2]
        bad=capture(a.executable,case,cpu)
        assert bad['comparison']['layers']['operand_bytes']['status']=='fail'
        assert bad['comparison']['layers']['architecture']['status']=='fail'
    finally:
        cpu.close()
    sources=['tools/check_cpu_timing_fixtures.py','tools/cpu_eu.py','tools/cpu_eu_timing.py']
    root=Path(__file__).resolve().parents[1]
    result={'passed':True,'exact_reuse_captures':records,'missing_tail_detected':bad,
            'missing_queue_image_detected':alias_errors,
            'source_sha256':{s:hashlib.sha256((root/s).read_bytes()).hexdigest() for s in sources},
            'executable_sha256':hashlib.sha256(a.executable.read_bytes()).hexdigest()}
    (a.output/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'passed':True,'captures':len(records),'fixture_defects_detected':2}))


if __name__=='__main__':
    main()
