# SPDX-License-Identifier: GPL-2.0-or-later
"""Real EU+BIU instruction execution using the common bank; no expected-data injection."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
from collections import Counter, deque
import json
import os
from pathlib import Path
from queue import Queue, Empty
import subprocess
from threading import Thread

from cpu_common import REGISTERS, LAYERS, compare, load_cases, operand_bytes, request
from cpu_transport import SyntheticMemory

FIELDS=('q_valid','q_byte','count','contents','code_cs','consume_ip','fetch_ip','q_take','redirect',
        'redirect_cs','redirect_ip','load_ready','idle','retire','fault','fault_opcode','eu_state',
        'halted','interrupt_taken','interrupt_kind','bus_valid','cancel','kind','address','lanes','data','phase','consumed','first','consumed_byte')
KINDS=('C','R','W','I','O','A')


class Cpu:
    def __init__(self,executable,latency=0,trace=None,code_fill=None):
        environment=dict(os.environ)
        environment=dict(ENV)
        self.process=subprocess.Popen([str(Path(executable).resolve())],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE,text=True,bufsize=1,env=environment)
        self.lines=Queue()
        def reader():
            for line in self.process.stdout:self.lines.put(line)
            self.lines.put('')
        self.reader=Thread(target=reader,daemon=True);self.reader.start()
        self.code_fill=code_fill;self.code_passthrough=set();self.code_prefill={}
        self.latency=latency;self.memory=SyntheticMemory(latency);self.expected=deque()
        self.output=dict.fromkeys(FIELDS,0);self.regs=dict.fromkeys(REGISTERS,0)
        self.bus=[];self.pending=None;self.transaction=0;self.generation=0;self.ticks=0
        self.test_busy=0;self.bus_hold=0;self.intr=0;self.nmi=0;self.interrupt_vector=0x20;self.previous_load=False;self.trace_path=trace;self.trace=[];self.retired_count=0
        self.step(reset=1)
        self.step()

    def step(self,*,reset=0,enable=0,load=0,start=0,run=0,regs=None):
        old=self.output
        complete=data=0
        loading=load and old['load_ready'] and not reset
        branch=old['redirect'] and not self.previous_load and not reset
        if reset:
            self.memory.tick(reset=True);self.expected.clear();self.pending=None;self.generation+=1
        else:
            if loading or branch:
                self.expected.clear();self.generation+=1
            if old['phase']==1:
                if self.pending is not None:raise AssertionError('overlapping CPU bus cycle')
                self.transaction+=1
                self.pending={'kind':KINDS[old['kind']],'address':old['address'],'lanes':old['lanes'],
                    'data':None,'t1':self.ticks,'sample':None,'t4':None,
                    'payload':(old['kind'],old['address'],old['lanes'],old['data']),
                    'epoch':self.generation-bool(loading or branch)}
            if old['bus_valid']:
                if self.pending is None or (old['kind'],old['address'],old['lanes'],old['data'])!=self.pending['payload']:
                    raise AssertionError('CPU bus payload changed while waiting')
            if old['phase'] in (3,4):
                t=self.pending

                if t['kind']=='A':
                    waits=t.get('waits',self.latency)
                    reply={'data':self.interrupt_vector} if waits==0 else None
                    t['waits']=max(0,waits-1)
                else:
                    reply=self.memory.tick({'id':self.transaction,'kind':t['kind'] if t['kind'] in ('I','O','W') else 'R',
                          'address':old['address'],'lanes':old['lanes'],'data':old['data']})
                if reply is not None:
                    complete=1;data=reply['data']
                    # SST's initial queue is a separate initial-state snapshot.
                    # Operand RAM can differ at the same physical addresses.
                    # Still fill the RTL queue through real CODE bus transfers.
                    if t['kind']=='C':
                        for lane in (0,1):
                            if not t['lanes']&(1<<lane):continue
                            address=(t['address']&~1)+lane
                            if address in self.code_prefill:
                                byte=self.code_prefill.pop(address)
                                data=(data & ~(255<<(8*lane))) | (byte<<(8*lane))
                    if t['kind']=='C' and self.code_fill is not None:
                        for lane in (0,1):
                            if not t['lanes']&(1<<lane):continue
                            address=(t['address']&~1)+lane
                            if address in self.code_passthrough:self.code_passthrough.remove(address)
                            else:data=(data & ~(255<<(8*lane))) | (self.code_fill<<(8*lane))
                    t['sample']=self.ticks;t['data']=data
                    if t['kind']=='C' and t['epoch']==self.generation and not(loading or branch):
                        self.expected.extend(byte for _,_,byte in operand_bytes([dict(t,kind='R')]))
            if old['phase']==5:
                if self.pending is None:raise AssertionError('CPU T4 without T1')
                self.pending['t4']=self.ticks
                self.bus.append({k:v for k,v in self.pending.items() if k not in ('payload','epoch')})
                self.pending=None
        values=[reset,enable,load,start,complete,data,self.intr,self.nmi,run,self.test_busy,self.bus_hold]+[int((regs or self.regs)[name]) for name in REGISTERS]
        self.process.stdin.write(' '.join(map(str,values))+'\n');self.process.stdin.flush()
        try:line=self.lines.get(timeout=5)
        except Empty as error:
            self.process.kill();self.process.wait(timeout=5)
            raise RuntimeError('CPU bridge tick timeout') from error
        if not line:raise RuntimeError('CPU bridge stopped: '+self.process.stderr.read()[:1000])
        values=list(map(int,line.split()))
        if len(values)!=len(FIELDS)+len(REGISTERS):raise RuntimeError('invalid CPU bridge response: '+line)
        self.output=dict(zip(FIELDS,values[:len(FIELDS)],strict=True))
        self.regs=dict(zip(REGISTERS,values[len(FIELDS):],strict=True))
        if not reset and not(loading or branch) and self.output['consumed']:
            if not self.expected or self.output['consumed_byte']!=self.expected.popleft():raise AssertionError('EU consumed wrong queue byte')
        observed=[(self.output['contents']>>(8*i))&255 for i in range(self.output['count'])]
        if self.output['count']>6 or observed!=list(self.expected):
            raise AssertionError(f'CPU queue conservation/flush tick={self.ticks}: {observed} != {list(self.expected)}')
        if self.output['retire']:self.retired_count+=1
        if self.trace_path:self.trace.append({'tick':self.ticks,'reset':reset,'load':load,'start':start,
                                             'enable':enable,'run':run,'intr':self.intr,'nmi':self.nmi,'inta_vector':self.interrupt_vector,
                                             'output':dict(self.output),'regs':dict(self.regs)})
        self.previous_load=bool(loading);self.ticks+=1
        return self.output

    def load(self,regs,ram):
        self.code_fill=None
        self.code_prefill={}
        self.step(reset=1)
        self.step()
        self.memory=SyntheticMemory(self.latency,ram)
        self.code_passthrough=set()
        self.bus.clear()
        if not self.output['load_ready']:raise AssertionError('state import not quiescent')
        self.step(load=1,regs=regs)
        self.step()
        assert self.regs['ip']==regs['ip'] and self.regs['cs']==regs['cs']

    def one(self,limit=20000):
        if not self.output['idle'] or self.output['fault']:raise AssertionError('instruction start not ready')
        self.step(enable=1,start=1)
        for _ in range(limit):
            if self.output['retire'] or self.output['fault']:return
            self.step(enable=1)
        raise AssertionError('CPU instruction watchdog')

    def observation(self,case):
        return {'schema':'pc1512-cpu-observation-v1','id':case['id'],'test_hash':case['source']['test_hash'],
            'status':'unsupported' if self.output['fault'] else 'ok','layers':['architecture','operand_bytes'],
            'regs':dict(self.regs),'ram':[[a,self.memory.memory[a]] for a,_ in case['expected']['ram']],
            'operand_bytes':operand_bytes(self.bus)}

    def close(self):
        if self.trace_path:
            self.trace_path.parent.mkdir(parents=True,exist_ok=True)
            self.trace_path.write_text(''.join(json.dumps(t)+'\n' for t in self.trace),encoding='utf-8')
        self.process.stdin.close();self.process.wait(timeout=5);self.reader.join(timeout=5)
        error=self.process.stderr.read();self.process.stdout.close();self.process.stderr.close()
        if self.process.returncode:raise RuntimeError('CPU bridge exit: '+str(self.process.returncode)+': '+error[:1000])


def conformance(executable,corpus,latency=0,limit=None,opcodes=("00","A1")):
    dut=Cpu(executable,latency)
    failures=[];observations=[];counts=Counter();ticks=0
    layer_counts={layer:Counter() for layer in LAYERS}
    try:
        for case in load_cases(Path(corpus),limit,opcodes):
            # The subject gets ONLY initial RAM/registers, and fetches/decode
            # every byte itself. Expected data is consulted only after retire.
            inputs=request(case)
            dut.load(inputs['initial']['regs'],inputs['initial']['ram'])
            before=dut.ticks;retired=dut.retired_count
            dut.one()
            if dut.retired_count-retired != 1:raise AssertionError('CPU did not retire exactly one instruction')
            observation=dut.observation(case)
            result=compare(case,observation)
            for layer,value in result['layers'].items():layer_counts[layer][value['status']]+=1
            if any(v['status']=='fail' for v in result['layers'].values()):
                failures.append({'comparison':result,'actual':observation})
            observations.append(observation)
            counts[case['source']['opcode']]+=1;ticks+=dut.ticks-before
            if len(failures)>=10:break
    finally:dut.close()
    return {'kind':'original minimal EU+BIU CPU instruction conformance','latency':latency,'cases':len(observations),
            'opcodes':dict(counts),'instruction_ticks':ticks,'instructions_retired':len(observations),
            'comparison_failures':len(failures),'failures':failures,'queue_mode':'cold fetch from initial RAM',
            'layers':{layer:dict(values) for layer,values in layer_counts.items()},
            'layers_claimed':['architecture','operand_bytes'],'physical_trace_claimed':False},observations


def initial(**changes):
    result=dict.fromkeys(REGISTERS,0)
    result.update(cs=0x1000,ds=0x2000,ss=0x3000,es=0x4000,ip=0,sp=0x8000,flags=0xf002)
    result.update(changes);return result


def program_ram(regs,program):
    return [[((regs['cs']<<4)+((regs['ip']+i)&0xffff))&0xfffff,byte] for i,byte in enumerate(program)]


def directed(executable,trace_dir):
    results=[]
    def run(name,latency,regs,program,checks,extra=(),final_ram=(),final_operands=None):
        dut=Cpu(executable,latency,Path(trace_dir)/(name+f'-{latency}.jsonl'))
        try:
            dut.load(regs,program_ram(regs,program)+list(extra))
            for expected in checks:
                dut.one()
                assert not dut.output['fault'],(name,dut.output)
                for register,value in expected.items():assert dut.regs[register]==value,(name,register,dut.regs[register],value)
            for address,value in final_ram:assert dut.memory.memory[address]==value,(name,'memory',address)
            if final_operands is not None:assert operand_bytes(dut.bus)==final_operands,(name,'operand trace')
            results.append({'name':name,'latency':latency,'instructions':len(checks),'ticks':dut.ticks,'status':'pass'})
        finally:dut.close()
    for latency in (0,1,7):
        run('mov-immediates-aliases',latency,initial(),[0xb8,0x34,0x12,0xb4,0xab,0xb0,0xcd,0xbc,0x00,0x01,0x90],
            [{'ax':0x1234,'ip':3},{'ax':0xab34,'ip':5},{'ax':0xabcd,'ip':7},{'sp':0x100,'ip':10},{'ip':11}])
        run('add-flags-registers',latency,initial(ax=0x7f01,flags=0xf602),[0x00,0xc4,0x00,0xc4,0x00,0xc0],
            [{'ax':0x8001,'flags':0xfe92,'ip':2},{'ax':0x8101,'flags':0xf686,'ip':4},{'ax':0x8102,'flags':0xf602,'ip':6}])
        run('bp-default-ss-and-last-prefix',latency,initial(bp=0x10,ax=1),
            [0x00,0x46,0xff,0x26,0x3e,0xa1,0x20,0x00],
            [{'flags':0xf006,'ip':3},{'ax':0x1234,'ip':8}],
            [(0x3000f,2),(0x20020,0x34),(0x20021,0x12),(0x40020,0x99),(0x40021,0x99)],
            final_ram=[(0x3000f,3)],final_operands=[['R',0x3000f,2],['W',0x3000f,3],['R',0x20020,0x34],['R',0x20021,0x12]])
        run('moffs-segment-wrap-and-stores',latency,initial(ax=0xabcd),
            [0x26,0xa3,0xff,0xff,0x26,0xa1,0xff,0xff,0xa0,0x21,0x00,0xa2,0x23,0x00],
            [{'ip':4},{'ax':0xabcd,'ip':8},{'ax':0xab56,'ip':11},{'ip':14}],[(0x20021,0x56)],
            final_ram=[(0x4ffff,0xcd),(0x40000,0xab),(0x20023,0x56)])
        run('near-jump-flush',latency,initial(),[0xeb,0x03,0xb8,0xff,0xff,0xb8,0x78,0x56],
            [{'ip':5},{'ax':0x5678,'ip':8}])
        run('backward-jump',latency,initial(ip=0xfffe),[0xeb,0xfe],
            [{'ip':0xfffe},{'ip':0xfffe},{'ip':0xfffe}])
        target=initial(cs=0x5000,ip=0x12)
        run('far-jump-flush',latency,initial(),[0xea,0x12,0x00,0x00,0x50],
            [{'cs':0x5000,'ip':0x12},{'ax':0x9abc,'ip':0x15}],program_ram(target,[0xb8,0xbc,0x9a]))
        run('self-modifying-keeps-queued-byte',latency,initial(),
            [0xb0,0xb8,0x2e,0xa2,0x07,0x00,0x90,0x90,0x34,0x12],
            [{'ax':0xb8,'ip':2},{'ip':6},{'ip':7},{'ax':0xb8,'ip':8}],
            final_ram=[(0x10007,0xb8)],final_operands=[['W',0x10007,0xb8]])
        run('self-modifying-jump-reloads-byte',latency,initial(),
            [0xb0,0xb8,0x2e,0xa2,0x07,0x00,0xeb,0xfe,0x90],
            [{'ax':0xb8,'ip':2},{'ip':6},{'ip':6},{'ip':0xffc0}],
            final_ram=[(0x10007,0xb8)],final_operands=[['W',0x10007,0xb8]])
        # Local unsupported status, not an invented 8086 exception or NOP.
        dut=Cpu(executable,latency,Path(trace_dir)/f'unsupported-{latency}.jsonl')
        try:
            regs=initial(ax=0x1234)
            dut.load(regs,program_ram(regs,[0x26,0x8d,0xc0]));dut.one()
            assert dut.output['fault'] and dut.output['fault_opcode']==0x8d and dut.regs==regs
            assert not operand_bytes(dut.bus)
            for _ in range(12):dut.step(enable=1)
            assert dut.output['fault'] and dut.regs==regs
            results.append({'name':'unsupported-is-not-nop','latency':latency,'instructions':0,'status':'pass'})
        finally:dut.close()
        # Reset while ADD has a write waiting: cancel it and architectural work.
        dut=Cpu(executable,latency,Path(trace_dir)/f'reset-write-{latency}.jsonl')
        try:
            regs=initial(ax=1)
            dut.load(regs,program_ram(regs,[0x00,0x06,0x00,0x01])+[[0x20100,0x22]])
            dut.step(enable=1,start=1)
            for _ in range(500):
                if dut.output['kind']==2 and dut.output['phase']==(4 if latency else 2):break
                dut.step(enable=1)
            else:raise AssertionError('reset write fixture not reached')
            dut.step(reset=1)
            for _ in range(12):dut.step()
            assert dut.memory.memory[0x20100]==0x22 and dut.regs['flags']==0xf002
            assert dut.regs['cs']==0xffff and dut.regs['ip']==0 and not dut.output['fault']
            results.append({'name':'reset-cancels-uncommitted-add','latency':latency,'instructions':0,'status':'pass'})
        finally:dut.close()
        dut=Cpu(executable,latency,Path(trace_dir)/f'cold-reset-vector-{latency}.jsonl')
        try:
            dut.memory=SyntheticMemory(latency,[[0xffff0+i,b] for i,b in enumerate([0xea,0,0,0,0xf0])]+
                [[0xf0000+i,b] for i,b in enumerate([0xb8,0x34,0x12])])
            assert dut.regs['cs']==0xffff and dut.regs['ip']==0 and dut.regs['flags']==0xf002
            dut.one();assert dut.regs['cs']==0xf000 and dut.regs['ip']==0
            dut.one();assert dut.regs['ax']==0x1234 and dut.regs['ip']==3
            results.append({'name':'cold-reset-authored-vector','latency':latency,'instructions':2,'status':'pass'})
        finally:dut.close()
    return results
