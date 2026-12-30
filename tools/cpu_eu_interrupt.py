# SPDX-License-Identifier: GPL-2.0-or-later
"""Authored external-event programs: SST does not exercise INTR/NMI/TF."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
from cpu_eu import Cpu,initial,program_ram
from cpu_common import operand_bytes
from pathlib import Path

def vector(number,cs=0x5000,ip=0x10):
    return [[number*4+i,b] for i,b in enumerate((ip&255,ip>>8,cs&255,cs>>8))]

def enter(cpu):
    before=cpu.retired_count
    for _ in range(1500):
        cpu.step(enable=1,start=1)
        assert not cpu.output['fault']
        assert cpu.retired_count==before,'interrupt entry must not retire a guest instruction'
        if cpu.output['interrupt_taken']:return
    raise AssertionError('interrupt entry watchdog')

def directed_interrupt(executable,trace_dir):
    results=[]
    for latency in (0,1,7):
        cpu=Cpu(executable,latency,Path(trace_dir)/f'interrupt-{latency}.jsonl')
        handler=program_ram(initial(cs=0x5000,ip=0x10),[0xcf])
        try:
            regs=initial(flags=0xf202)
            cpu.load(regs,program_ram(regs,[0x90,0x90])+vector(0x20)+handler)
            cpu.interrupt_vector=0x20;cpu.intr=1;enter(cpu)
            assert cpu.regs==dict(regs,cs=0x5000,ip=0x10,sp=0x7ffa,flags=0xf002)
            assert cpu.output['interrupt_kind']==3
            assert [t['kind'] for t in cpu.bus if t['kind']=='A']==['A','A']
            actual=operand_bytes([t for t in cpu.bus if t['kind']!='A'])
            assert actual==[['R',0x80,0x10],['R',0x81,0],['R',0x82,0],['R',0x83,0x50],
                ['W',0x37ffe,2],['W',0x37fff,0xf2],['W',0x37ffc,0],['W',0x37ffd,0x10],['W',0x37ffa,0],['W',0x37ffb,0]]
            cpu.intr=0;cpu.one();assert cpu.regs==regs
            results.append({'name':'intr-two-inta-vector-stack-and-iret','latency':latency,'instructions':1,'status':'pass'})
            # A held NMI is one event, not a level-triggered flood.
            regs=initial();cpu.load(regs,program_ram(regs,[0x90,0x90])+vector(2)+handler)
            cpu.nmi=1;cpu.step();enter(cpu)
            assert cpu.output['interrupt_kind']==2 and not any(t['kind']=='A' for t in cpu.bus)
            cpu.one();assert cpu.regs==regs
            cpu.one();assert cpu.regs['ip']==1
            cpu.nmi=0;cpu.step();cpu.nmi=1;cpu.step();enter(cpu)
            assert cpu.output['interrupt_kind']==2
            cpu.nmi=0
            results.append({'name':'nmi-edge-hold-rearm-no-inta','latency':latency,'instructions':2,'status':'pass'})
            # STI permits the following instruction to complete before INTR.
            regs=initial();cpu.load(regs,program_ram(regs,[0xfb,0x90,0x90])+vector(0x20)+handler)
            cpu.intr=1;cpu.one();assert cpu.regs['ip']==1 and cpu.regs['flags']==0xf202
            cpu.one();assert cpu.regs['ip']==2
            enter(cpu);assert cpu.regs['cs']==0x5000 and cpu.memory.memory[0x37ffa]==2
            cpu.intr=0
            results.append({'name':'sti-one-instruction-shadow','latency':latency,'instructions':2,'status':'pass'})
            # MOV SS protects the stack-pointer update, including a pending NMI.
            regs=initial(ax=0x4000,flags=0xf202)
            cpu.load(regs,program_ram(regs,[0x8e,0xd0,0xbc,0x00,0x10,0x90])+vector(2)+handler)
            cpu.one();assert cpu.regs['ss']==0x4000 and cpu.regs['ip']==2
            cpu.nmi=1;cpu.step();cpu.one();assert cpu.regs['sp']==0x1000 and cpu.regs['ip']==5
            enter(cpu);assert cpu.regs['sp']==0x0ffa and cpu.memory.memory[0x40ffa]==5
            cpu.nmi=0
            results.append({'name':'mov-ss-shadow-covers-sp-update-and-nmi','latency':latency,'instructions':2,'status':'pass'})
            # HLT retires once, waits, and wakes on an enabled interrupt.
            regs=initial(flags=0xf202)
            cpu.load(regs,program_ram(regs,[0xf4,0x90])+vector(0x20)+handler)
            cpu.one();before=cpu.retired_count
            assert cpu.output['halted'] and cpu.regs['ip']==1
            for _ in range(20):cpu.step(enable=1,start=1)
            assert cpu.output['halted'] and cpu.retired_count==before and cpu.regs['ip']==1
            cpu.intr=1;enter(cpu);assert not cpu.output['halted'] and cpu.memory.memory[0x37ffa]==1
            cpu.intr=0
            results.append({'name':'hlt-wait-and-enabled-intr-wakeup','latency':latency,'instructions':1,'status':'pass'})
            regs=initial()
            cpu.load(regs,program_ram(regs,[0xf4,0x90])+vector(2)+handler)
            cpu.one();cpu.intr=1;before=cpu.retired_count
            for _ in range(20):cpu.step(enable=1,start=1)
            assert cpu.output['halted'] and cpu.retired_count==before
            cpu.nmi=1;cpu.step();enter(cpu)
            assert cpu.output['interrupt_kind']==2 and not any(t['kind']=='A' for t in cpu.bus)
            cpu.intr=0;cpu.nmi=0
            results.append({'name':'hlt-masked-intr-and-nmi-wakeup','latency':latency,'instructions':1,'status':'pass'})
            # TF is sampled before the instruction; IRET restoring it does not trap itself.
            regs=initial(flags=0xf102)
            cpu.load(regs,program_ram(regs,[0x90,0x90])+vector(1)+handler)
            cpu.one();assert cpu.regs['ip']==1
            enter(cpu);assert cpu.output['interrupt_kind']==1 and cpu.memory.memory[0x37ffa]==1
            cpu.one();assert cpu.regs['ip']==1 and cpu.regs['flags']==0xf102
            cpu.one();assert cpu.regs['ip']==2
            enter(cpu);assert cpu.memory.memory[0x37ffa]==2
            results.append({'name':'tf-sampling-and-iret-restoration','latency':latency,'instructions':3,'status':'pass'})
            # NMI outranks INTR; INTR outranks pending single-step per Intel table 2-3.
            regs=initial(flags=0xf302)
            cpu.load(regs,program_ram(regs,[0x90])+vector(1)+vector(2)+vector(0x20)+handler)
            cpu.one();cpu.intr=1;cpu.nmi=1;cpu.step();enter(cpu)
            assert cpu.output['interrupt_kind']==2 and not any(t['kind']=='A' for t in cpu.bus)
            cpu.intr=0;cpu.nmi=0;enter(cpu)
            assert cpu.output['interrupt_kind']==1
            results.append({'name':'nmi-priority-and-pending-trap-before-isr','latency':latency,'instructions':1,'status':'pass'})
            regs=initial(flags=0xf302)
            cpu.load(regs,program_ram(regs,[0x90])+vector(1)+vector(0x20)+handler)
            cpu.one();cpu.intr=1;enter(cpu)
            assert cpu.output['interrupt_kind']==3 and len([t for t in cpu.bus if t['kind']=='A'])==2
            cpu.intr=0;enter(cpu);assert cpu.output['interrupt_kind']==1
            results.append({'name':'intr-before-pending-single-step','latency':latency,'instructions':1,'status':'pass'})
        finally:cpu.close()
    return results

def acknowledge_probe(executable):
    cpu=Cpu(executable,0)
    try:
        regs=initial(flags=0xf202)
        cpu.load(regs,program_ram(regs,[0x90])+vector(0x20))
        cpu.intr=1;enter(cpu)
        assert cpu.regs==dict(regs,sp=0x7ffa,cs=0x5000,ip=0x10,flags=0xf002)
        return len([t for t in cpu.bus if t['kind']=='A'])
    finally:cpu.close()
