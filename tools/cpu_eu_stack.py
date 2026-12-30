# SPDX-License-Identifier: GPL-2.0-or-later
"""Directed stack ordering, 8086 PUSH SP, all Jcc predicates and loop edges."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
from cpu_eu import Cpu,initial,program_ram
from cpu_common import operand_bytes

def directed_stack(executable,trace_dir):
    results=[]
    for latency in (0,1,7):
        cpu=Cpu(executable,latency)
        try:
            count=0
            for combination in range(32):
                of,cf,zf,sf,pf=[bool(combination & (1<<i)) for i in range(5)]
                flags=0xf002+sum(int(v)*(1<<bit) for v,bit in zip((of,cf,zf,sf,pf),(11,0,6,7,2)))
                predicates=[of,not of,cf,not cf,zf,not zf,cf or zf,not(cf or zf),
                            sf,not sf,pf,not pf,sf!=of,sf==of,zf or sf!=of,not(zf or sf!=of)]
                for condition,taken in enumerate(predicates):
                    regs=initial(ip=0xfffe,flags=flags);expected=dict(regs,ip=0x7e if taken else 0)
                    cpu.load(regs,program_ram(regs,[0x70+condition,0x7e]));cpu.one()
                    assert cpu.regs==expected and not cpu.output['fault'],(condition,combination,cpu.regs,expected)
                    assert not operand_bytes(cpu.bus);count+=1
            results.append({'name':'all-jcc-predicates-and-ip-wrap','latency':latency,'instructions':count,'status':'pass'})
            count=0
            for opcode in range(0xe0,0xe4):
                for cx in (0,1,2,0xffff):
                    for zf in (False,True):
                        regs=initial(cx=cx,flags=0xf002+(0x40 if zf else 0))
                        remaining=(cx-1)&0xffff if opcode!=0xe3 else cx
                        taken=cx==0 if opcode==0xe3 else remaining!=0 and (opcode==0xe2 or (zf if opcode==0xe1 else not zf))
                        expected=dict(regs,cx=remaining,ip=0 if taken else 2)
                        cpu.load(regs,program_ram(regs,[opcode,0xfe]));cpu.one()
                        assert cpu.regs==expected and not cpu.output['fault'];count+=1
            results.append({'name':'loop-jcxz-zero-wrap-and-flags','latency':latency,'instructions':count,'status':'pass'})
            regs=initial(sp=1,ss=0xffff,ip=0xfffc)
            cpu.load(regs,program_ram(regs,[0x54,0x58,0x50,0x5c]));expected=dict(regs)
            for change in ({'sp':0xffff,'ip':0xfffd},{'sp':1,'ax':0xffff,'ip':0xfffe},
                           {'sp':0xffff,'ip':0xffff},{'sp':0xffff,'ip':0}):
                expected.update(change);cpu.one();assert cpu.regs==expected and not cpu.output['fault']
            assert operand_bytes(cpu.bus)==[['W',0x0ffef,255],['W',0xffff0,255],['R',0x0ffef,255],['R',0xffff0,255]]*2
            results.append({'name':'push-sp-predecrement-pop-sp-and-wrap','latency':latency,'instructions':4,'status':'pass'})
            regs=initial();cpu.load(regs,program_ram(regs,[0xe8,3,0,0xeb,5,0x90,0xb8,0x34,0x12,0xc3,0x90]));expected=dict(regs)
            for change in ({'sp':0x7ffe,'ip':6},{'ax':0x1234,'ip':9},{'sp':0x8000,'ip':3},{'ip':10},{'ip':11}):
                expected.update(change);cpu.one();assert cpu.regs==expected and not cpu.output['fault']
            assert operand_bytes(cpu.bus)==[['W',0x37ffe,3],['W',0x37fff,0],['R',0x37ffe,3],['R',0x37fff,0]]
            results.append({'name':'near-call-return-and-prefetch-redirect','latency':latency,'instructions':5,'status':'pass'})
            regs=initial();target=initial(cs=0x5000)
            cpu.load(regs,program_ram(regs,[0x9a,0,0,0,0x50,0x90])+program_ram(target,[0xb8,0xcd,0xab,0xcb]));expected=dict(regs)
            for change in ({'sp':0x7ffc,'cs':0x5000,'ip':0},{'ax':0xabcd,'ip':3},
                           {'sp':0x8000,'cs':0x1000,'ip':5},{'ip':6}):
                expected.update(change);cpu.one();assert cpu.regs==expected and not cpu.output['fault']
            assert operand_bytes(cpu.bus)==[['W',0x37ffe,0],['W',0x37fff,0x10],['W',0x37ffc,5],['W',0x37ffd,0],
                                           ['R',0x37ffc,5],['R',0x37ffd,0],['R',0x37ffe,0],['R',0x37fff,0x10]]
            results.append({'name':'far-call-return-stack-order','latency':latency,'instructions':4,'status':'pass'})
        finally:cpu.close()
    return results
