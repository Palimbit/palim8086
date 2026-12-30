# SPDX-License-Identifier: GPL-2.0-or-later
"""Continuous EU execution: dependencies, opcode read-ahead and event boundaries."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
from pathlib import Path
from cpu_eu import Cpu, initial, program_ram
from cpu_eu_interrupt import vector


def directed_stream(executable, trace_dir):
    results=[]
    for latency in (0,1,7):
        cpu=Cpu(executable,latency,Path(trace_dir)/f'stream-boundaries-{latency}.jsonl')
        def until(predicate,limit=20000):
            for _ in range(limit):
                cpu.step(enable=1,run=1)
                assert not cpu.output['fault'],cpu.output
                if predicate():return
            raise AssertionError('continuous execution watchdog')
        try:
            # DOS Plus has adjacent REP STOSB / LODSW. With continuous
            # decode, the retiring REP prefix must not suppress LODSW at CX=0.
            for prefix in (0xf2,0xf3):
                for count in (0,1,7):
                    for opcode in (0xac,0xad,0xa4,0xa5,0xaa,0xab,0xa6,0xa7,0xae,0xaf):
                        regs=initial(ax=0x2000,cx=count,si=0x100,di=0x200)
                        cpu.load(regs,program_ram(regs,[prefix,0xaa,opcode,0xf4])+
                                 [[0x20100,0x34],[0x20101,0x12],
                                  [0x40200+count,0x34],[0x40201+count,0x12]])
                        before=cpu.retired_count
                        until(lambda:cpu.output['halted'])
                        word=opcode&1;delta=1+word
                        assert cpu.retired_count-before==3
                        assert cpu.regs['cx']==0 and cpu.regs['ip']==4
                        assert cpu.regs['si']==0x100+(delta if opcode in (0xac,0xad,0xa4,0xa5,0xa6,0xa7) else 0),('adjacent-string-source-advance',cpu.regs)
                        assert cpu.regs['di']==0x200+count+(delta if opcode not in (0xac,0xad) else 0),cpu.regs
                        if opcode in (0xac,0xad):assert cpu.regs['ax']==(0x1234 if word else 0x2034),cpu.regs
                        if opcode in (0xa4,0xa5):
                            assert cpu.memory.memory[0x40200+count]==0x34
                            if word:assert cpu.memory.memory[0x40201+count]==0x12
                        if opcode in (0xaa,0xab):
                            assert cpu.memory.memory[0x40200+count]==0
                            if word:assert cpu.memory.memory[0x40201+count]==0x20
                        if opcode in (0xa6,0xa7):assert cpu.regs['flags']&0x40
                        if opcode in (0xae,0xaf):assert not cpu.regs['flags']&0x40
            results.append(dict(name='stream-rep-prefix-expires-before-adjacent-string',latency=latency,cases=60,status='pass'))

            # The prefix after an early write completion is buffered, then consumed
            # once. The next unprefixed load must use DS, and PUSH/POP depend on AX.
            regs=initial(ax=1)
            program=[0x00,0x06,0x20,0x00,0x26,0xa1,0x20,0x00,
                     0xa1,0x20,0x00,0x50,0x5f,0xf4]
            cpu.load(regs,program_ram(regs,program)+
                     [[0x20020,2],[0x20021,0x12],[0x40020,0x78],[0x40021,0x56]])
            before=cpu.retired_count
            until(lambda:cpu.output['halted'])
            assert cpu.retired_count-before==6
            assert cpu.regs==dict(regs,ax=0x1203,di=0x1203,ip=14,flags=0xf006)
            assert cpu.memory.memory[0x20020]==3
            results.append(dict(name='stream-write-read-ahead-prefix-and-dependencies',latency=latency,status='pass'))

            handler=program_ram(initial(cs=0x5000,ip=0x10),[0xcf])
            regs=initial()
            cpu.load(regs,program_ram(regs,[0xfb,0x90,0xf4])+vector(0x20)+handler)
            before=cpu.retired_count;cpu.intr=1
            until(lambda:cpu.output['interrupt_taken'])
            assert cpu.output['interrupt_kind']==3 and cpu.retired_count-before==2
            assert cpu.memory.memory[0x37ffa]==2
            assert len([t for t in cpu.bus if t['kind']=='A'])==2
            cpu.intr=0
            until(lambda:cpu.output['halted'])
            assert cpu.regs==dict(regs,ip=3,flags=0xf202)
            results.append(dict(name='stream-sti-shadow-intr-iret-hlt',latency=latency,status='pass'))

            regs=initial(ax=0x4000,flags=0xf202)
            cpu.load(regs,program_ram(regs,[0x8e,0xd0,0xbc,0,0x10,0xf4])+vector(2)+handler)
            until(lambda:cpu.output['retire'])
            assert cpu.regs['ss']==0x4000 and cpu.regs['ip']==2
            cpu.nmi=1
            until(lambda:cpu.output['interrupt_taken'])
            assert cpu.output['interrupt_kind']==2 and cpu.regs['sp']==0x0ffa
            assert cpu.memory.memory[0x40ffa]==5
            cpu.nmi=0
            until(lambda:cpu.output['halted'])
            assert cpu.regs==dict(regs,ss=0x4000,sp=0x1000,ip=6)
            results.append(dict(name='stream-mov-ss-shadow-nmi-and-iret',latency=latency,status='pass'))

            regs=initial(flags=0xf102)
            cpu.load(regs,program_ram(regs,[0x90,0x90,0xf4])+vector(1)+handler)
            before=cpu.retired_count
            until(lambda:cpu.output['interrupt_taken'])
            assert cpu.retired_count-before==1 and cpu.output['interrupt_kind']==1
            assert cpu.memory.memory[0x37ffa]==1
            until(lambda:cpu.output['interrupt_taken'])
            assert cpu.retired_count-before==3 # NOP, IRET, NOP; IRET does not trap itself.
            assert cpu.memory.memory[0x37ffa]==2
            results.append(dict(name='stream-tf-sampling-and-iret',latency=latency,status='pass'))
        finally:cpu.close()
    return results
