# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare actual prefilled EU/BIU clocks with SST; discrepancies are not passes."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,copy,hashlib,json
from collections import Counter
from pathlib import Path
from cpu_eu import Cpu
from cpu_common import load_cases,request,compare,operand_bytes

def capture(executable,case,cpu=None):
    owned=cpu is None
    if owned:cpu=Cpu(executable,0)
    try:
        inputs=request(case);cpu.load(inputs['initial']['regs'],inputs['initial']['ram'])
        seed=case['initial']['queue']
        assert len(seed) in (5,6),'capture requires the documented full initial queue'
        regs=inputs['initial']['regs']
        # Queue bytes are initial state, not expected results. Data RAM may alias
        # their addresses and must retain its independent operand values.
        cpu.code_prefill={((regs['cs']<<4)+((regs['ip']+i)&0xffff))&0xfffff:byte
                          for i,byte in enumerate(seed)}
        for _ in range(100):
            if cpu.output['count']==len(seed) and cpu.output['phase']==0:break
            cpu.step(enable=1)
        else:raise AssertionError('prefill did not settle')
        assert list(cpu.expected)==seed and not cpu.code_prefill,'CODE-fetched initial queue differs from supplied initial queue'
        assert cpu.output['fetch_ip']==(case['initial']['regs']['ip']+len(seed))&0xffff
        assert cpu.pending is None
        # SST supplies remaining instruction bytes beyond a 5/6-byte initial
        # queue, then NOPs. Pass those initial RAM bytes through once; never use
        # expected cycles, effective addresses or final data as stimuli.
        cpu.code_passthrough={((regs['cs']<<4)+((regs['ip']+i)&0xffff))&0xfffff
                              for i in range(len(seed),len(case['bytes']))}
        cpu.code_fill=0x90
        cpu.bus.clear()
        cpu.step(start=1,enable=1,run=1)
        first=None;end=None;reads=[];retired=False;observation=None
        # All times below are clocks of the RTL, never inferred from expected cycles.
        for _ in range(20000):
            flushing=cpu.output['redirect'] and not cpu.previous_load
            cpu.step(enable=1,run=1)
            tick=cpu.ticks # Actual queue action sampled before the edge; QS is delayed one clock.
            if cpu.output['fault']:raise AssertionError('timing subject unsupported')
            was_retired=retired
            if cpu.output['retire'] and not retired:
                observation=cpu.observation(case);retired=True
            if cpu.output['consumed']:
                status='F' if cpu.output['first'] else 'S'
                if first is not None and status=='F' and (was_retired or retired):
                    end=tick;break
                if first is None:first=tick
                reads.append((tick,status,cpu.output['consumed_byte']))
            elif flushing:reads.append((tick,'E',0))
        assert first is not None and end is not None and observation
        bus=list(cpu.bus)
        if cpu.pending:bus.append({k:v for k,v in cpu.pending.items() if k not in ('payload','epoch')})
        projected=[]
        for transfer in bus:
            if not first<=transfer['t1']<end:continue
            t=dict(transfer)
            for field in ('t1','sample','t4'):
                if t[field] is not None:t[field]=t[field]-first if t[field]<end else None
            if t['sample'] is None:t['data']=None
            projected.append(t)
        observation['operand_bytes']=operand_bytes(bus)
        observation.update(layers=['architecture','operand_bytes','bus_cycles','queue_reads'],
            qualification={'queue_mode':'sst-prefilled','boundary':'sst-F-to-next-F','clock_domain':'cpu'},
            bus_cycles=projected,queue_reads=[[status,byte] for _,status,byte in reads if status in ('F','S')])
        result=compare(case,observation)
        # Clock-free queue read sequence is only one layer; record exact QS clocks separately.
        expected_qs=[[i,c[9],c[10] if c[9] in ('F','S') else 0] for i,c in enumerate(case['original']['cycles']) if c[9]!='-']
        actual_qs=[[t-first,status,byte] for t,status,byte in reads]
        return {'id':case['id'],'comparison':result,'observation':observation,
                'initial_queue_equal':True,'rtl_clocks':end-first,'SST_clocks':len(case['original']['cycles']),
                'QS_clocks_equal':actual_qs==expected_qs,'rtl_QS':actual_qs,'SST_QS':expected_qs}
    finally:
        if owned:cpu.close()

def main():
    p=argparse.ArgumentParser();p.add_argument('--executable',required=True,type=Path)
    p.add_argument('--corpus',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
    p.add_argument('--opcodes',default='00,01,29,39,84,8B,A1,50,70');p.add_argument('--limit',type=int,default=20)
    p.add_argument('--skip',type=int,default=0,help='exclude the first N records of every opcode')
    p.add_argument('--require-exact',action='store_true',help='fail on bus, QS clock or duration differences')
    a=p.parse_args()
    if a.skip<0 or a.limit<1 or a.skip+a.limit>2000:p.error('invalid per-opcode selection')
    root=Path(__file__).resolve().parents[1]
    compiled=json.loads((a.executable.resolve().parent.parent/'result.json').read_text())
    for name,digest in compiled['compiled_rtl_sha256'].items():
        assert hashlib.sha256((root/'rtl/cpu'/name).read_bytes()).hexdigest()==digest,'executable/source mismatch: '+name
    assert compiled['executable_sha256']==hashlib.sha256(a.executable.read_bytes()).hexdigest()
    assert not a.output.exists();a.output.mkdir(parents=True)
    cases=[c for c in load_cases(a.corpus,a.skip+a.limit,a.opcodes.split(','))
           if int(c['id'].rsplit('/',1)[1])>=a.skip]
    assert len(cases)==a.limit*len(a.opcodes.split(','))
    records=[capture(a.executable,c) for c in cases]
    counts={layer:dict(Counter(r['comparison']['layers'][layer]['status'] for r in records))
            for layer in ('architecture','operand_bytes','bus_cycles','queue_reads','trace')}
    assert counts['architecture']==counts['operand_bytes']=={'pass':len(records)}
    # Intentional detector check: corrupt a known-matching queue observation after execution.
    case=load_cases(a.corpus,1,('00',))[0];good=capture(a.executable,case)
    bad=dict(good['observation']);bad['queue_reads']=[['F',255]]
    assert compare(case,bad)['layers']['queue_reads']['status']=='fail'
    bad=copy.deepcopy(good['observation']);bad['bus_cycles'][0]['t1']+=1
    assert compare(case,bad)['layers']['bus_cycles']['status']=='fail'
    completed=next(c for c in load_cases(a.corpus,20,('29',))
                   if any(t['sample'] is not None and t['kind']=='C' for t in c['expected']['bus_cycles']))
    good_completed=capture(a.executable,completed)
    bad=copy.deepcopy(good_completed['observation'])
    next(t for t in bad['bus_cycles'] if t['kind']=='C' and t['sample'] is not None)['data']^=1
    assert compare(completed,bad)['layers']['bus_cycles']['status']=='fail'
    # Regression for the trailing bus clock formerly omitted at the next-F edge.
    assert good['observation']['bus_cycles'][0]['t1']==good['SST_clocks']-1
    boundary=capture(a.executable,load_cases(a.corpus,2,('29',))[1])
    assert boundary['observation']['bus_cycles'][-1]['sample']==boundary['SST_clocks']-1
    paths=['rtl/cpu/palim8086_eu.sv','rtl/cpu/palim8086_biu.sv','rtl/cpu/palim8086_queue.sv',
           'rtl/cpu/palim8086_minimal.sv','sim/cpu_eu_bridge.cpp','tools/cpu_eu_timing.py','tools/cpu_eu.py','tools/cpu_common.py']
    summary={'schema':'pc1512-eu-temporal-comparison-v1','cases':len(records),'layers':counts,
        'initial_queue':'SST initial-state queue image supplied only to real CODE prefill transfers; operand RAM is independent; no direct RTL queue seed',
        'boundary':'first QS F through clock before next instruction QS F, prefixes included',
        'wait_states':0,'QS_exact_clock_passes':sum(r['QS_clocks_equal'] for r in records),
        'clock_count_matches':sum(r['rtl_clocks']==r['SST_clocks'] for r in records),
        'skip_per_opcode':a.skip,'records_per_opcode':a.limit,
        'code_fixture':'initial RAM supplies remaining instruction bytes once after natural prefill, then CODE returns 90h; no expected cycles/data injection',
        'queue_corruption_detected':True,'bus_clock_corruption_detected':True,'bus_data_corruption_detected':True,
        'boundary_T1_T3_regressions_passed':True,'Intel_EU_BIU_timing_qualified':False,
        'trace':'not-run: multiplexed pins/8288/READY electrical sampling not implemented',
        'executable_sha256':hashlib.sha256(a.executable.read_bytes()).hexdigest(),
        'source_sha256':{x:hashlib.sha256((root/x).read_bytes()).hexdigest() for x in paths},
        'VDU_SDRAM_modified':False}
    summary['exact_subset_pass']=all(v=={'pass':len(records)} for k,v in counts.items() if k!='trace') and \
        summary['QS_exact_clock_passes']==summary['clock_count_matches']==len(records)
    for path,digest in summary['source_sha256'].items():
        target=a.output/'source-snapshot'/path;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes((root/path).read_bytes())
        assert hashlib.sha256(target.read_bytes()).hexdigest()==digest
    (a.output/'observations.json').write_bytes((json.dumps(records,indent=2)+'\n').encode())
    (a.output/'result.json').write_bytes((json.dumps(summary,indent=2)+'\n').encode())
    print(json.dumps(summary,indent=2))
    return int(a.require_exact and not summary['exact_subset_pass'])

if __name__=='__main__':raise SystemExit(main())
