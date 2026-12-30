# SPDX-License-Identifier: GPL-2.0-or-later
"""REP boundaries, zero count, direction, segment rules and interrupted restart."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
from cpu_eu import Cpu,initial,program_ram
from cpu_eu_alu import reference
from cpu_eu_interrupt import vector,enter
from cpu_common import operand_bytes
from pathlib import Path

def directed_strings(executable,trace_dir):
    results=[]
    for latency in (0,1,7):
        cpu=Cpu(executable,latency,Path(trace_dir)/f'strings-{latency}.jsonl')
        try:
            regs=initial(cx=0,si=0xffff,di=0xffff,flags=0xfed7)
            for opcode in (0xa4,0xa5,0xa6,0xa7,0xaa,0xab,0xac,0xad,0xae,0xaf):
                cpu.load(regs,program_ram(regs,[0xf3,opcode]));cpu.one()
                assert cpu.regs==dict(regs,ip=2) and not operand_bytes(cpu.bus)
            results.append({'name':'rep-zero-count-no-access-no-flags-change','latency':latency,'instructions':10,'status':'pass'})
            # Explicit source override, fixed ES destination, DF=1 and offset wrap.
            regs=initial(cx=2,si=1,di=0xffff,ds=0x1000,ss=0x3000,es=0x4000,flags=0xf402)
            source=[[0x30001,0x34],[0x30002,0x12],[0x3ffff,0x78],[0x30000,0x56]]
            cpu.load(regs,program_ram(regs,[0x36,0xf3,0xa5])+source);cpu.one()
            assert cpu.regs==dict(regs,cx=0,si=0xfffd,di=0xfffb,ip=3)
            assert operand_bytes(cpu.bus)==[['R',0x30001,0x34],['R',0x30002,0x12],['W',0x4ffff,0x34],['W',0x40000,0x12],
                ['R',0x3ffff,0x78],['R',0x30000,0x56],['W',0x4fffd,0x78],['W',0x4fffe,0x56]]
            results.append({'name':'rep-movsw-df-source-override-es-fixed-wrap','latency':latency,'instructions':1,'status':'pass'})
            # CMPS REPE ends at mismatch; REPNE SCAS ends at equality.
            regs=initial(cx=4,si=0,di=0)
            extra=[[0x20000+i,v] for i,v in enumerate((1,2,3,4))]+[[0x40000+i,v] for i,v in enumerate((1,9,3,4))]
            cpu.load(regs,program_ram(regs,[0xf3,0xa6])+extra);cpu.one()
            _,flags=reference(5,2,9,False,regs['flags'])
            assert cpu.regs==dict(regs,cx=2,si=2,di=2,flags=flags,ip=2)
            assert operand_bytes(cpu.bus)==[['R',0x20000,1],['R',0x40000,1],['R',0x20001,2],['R',0x40001,9]]
            regs=initial(ax=3,cx=4)
            cpu.load(regs,program_ram(regs,[0xf2,0xae])+[[0x40000+i,v] for i,v in enumerate((1,2,3,4))]);cpu.one()
            _,flags=reference(5,3,3,False,regs['flags'])
            assert cpu.regs==dict(regs,cx=1,di=3,flags=flags,ip=2)
            assert operand_bytes(cpu.bus)==[['R',0x40000,1],['R',0x40001,2],['R',0x40002,3]]
            results.append({'name':'repe-cmps-mismatch-repne-scas-match','latency':latency,'instructions':2,'status':'pass'})
            # Interrupt only between complete elements; return to prefix with remaining CX.
            regs=initial(cx=4,flags=0xf202)
            handler=program_ram(initial(cs=0x5000,ip=0x10),[0xcf])
            cpu.load(regs,program_ram(regs,[0xf3,0xa4,0xf4])+[[0x20000+i,i+1] for i in range(4)]+vector(0x20)+handler)
            cpu.step(enable=1,start=1)
            for _ in range(1000):
                if cpu.output['eu_state']==51:break
                cpu.step(enable=1)
            else:raise AssertionError('REP completed-element boundary not reached')
            assert cpu.regs['cx']==3 and cpu.regs['si']==1 and cpu.regs['di']==1 and cpu.regs['ip']==0
            assert cpu.memory.memory[0x40000]==1 and cpu.memory.memory[0x40001]==0
            cpu.intr=1;enter(cpu)
            assert cpu.memory.memory[0x37ffa]==0 and cpu.regs['cx']==3
            cpu.intr=0;cpu.one();assert cpu.regs==dict(regs,cx=3,si=1,di=1)
            cpu.one();assert cpu.regs==dict(regs,cx=0,si=4,di=4,ip=2)
            writes=[b for b in operand_bytes(cpu.bus) if b[0]=='W' and 0x40000<=b[1]<0x40004]
            assert writes==[['W',0x40000+i,i+1] for i in range(4)]
            results.append({'name':'rep-interrupt-complete-element-and-restart-prefix','latency':latency,'instructions':2,'status':'pass'})
        finally:cpu.close()
    return results

def sustained(executable,latency,trace_dir,streaming=False):
    cpu=Cpu(executable,latency,Path(trace_dir)/f'sustained-{latency}-{int(streaming)}.jsonl')
    try:
        regs=initial(flags=0xf202)
        program=[0xb8,0,0,0xb9,100,0,0x05,1,0,0xe2,0xfb,0xa3,0,1,0xf4]
        handler=program_ram(initial(cs=0x5000,ip=0x10),[0x43,0xcf])
        cpu.load(regs,program_ram(regs,program)+vector(0x20)+handler)
        before=cpu.retired_count;injected=False;entries=0
        for _ in range(100000):
            if not injected and cpu.retired_count-before>=20:cpu.intr=1;injected=True
            cpu.step(enable=1,run=int(streaming),start=int(not streaming and cpu.output['idle'] and not cpu.output['halted']))
            assert not cpu.output['fault']
            if cpu.output['interrupt_taken']:entries+=1;cpu.intr=0
            if cpu.output['halted']:break
        else:raise AssertionError('sustained program watchdog')
        assert entries==1 and cpu.retired_count-before==206
        assert cpu.regs==dict(regs,ax=100,bx=1,cx=0,ip=15)
        assert cpu.memory.memory[0x20100]==100 and cpu.memory.memory[0x20101]==0
        assert len([t for t in cpu.bus if t['kind']=='A'])==2
        return {'name':'continuous-100-iteration-loop-with-intr-iret-hlt','latency':latency,
                'instructions':206,'interrupt_entries':entries,'streaming':streaming,'status':'pass'}
    finally:cpu.close()
