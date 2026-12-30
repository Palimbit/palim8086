# SPDX-License-Identifier: GPL-2.0-or-later
"""Segment, address-only and exchange invariants outside randomized SST."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
from cpu_eu import Cpu, initial, program_ram
from cpu_eu_data import read_register,write_register
from cpu_common import operand_bytes

def directed_transfer(executable,trace_dir):
    results=[]
    for latency in (0,1,7):
        cpu=Cpu(executable,latency)
        try:
            count=0
            for word in (0,1):
                for reg in range(8):
                    for rm in range(8):
                        regs=initial(ax=0x1234,cx=0x5678,dx=0x9abc,bx=0xdef0,sp=0x1122,bp=0x3344,si=0x5566,di=0x7788,flags=0xfed7)
                        expected=dict(regs,ip=2)
                        write_register(expected,reg,word,read_register(regs,rm,word))
                        write_register(expected,rm,word,read_register(regs,reg,word))
                        cpu.load(regs,program_ram(regs,[0x86+word,0xc0+reg*8+rm]));cpu.one()
                        assert not cpu.output['fault'] and cpu.regs==expected,(word,reg,rm,cpu.regs,expected)
                        assert not operand_bytes(cpu.bus);count+=1
            results.append({'name':'xchg-all-register-aliases','latency':latency,'instructions':count,'status':'pass'})
            regs=initial(ax=0xbeef,bp=0xffff,si=2,flags=0xfed7)
            program=[0x8e,0xc0,0x8c,0xc1,0x8e,0xd0,0x8c,0xd2, # ES, SS, GP copies
                     0x26,0x8d,0x5a,0xff, # LEA BX,[BP+SI-1], must not access memory
                     0xc7,0x06,0x11,0,0x34,0x12, # MOV word [11],1234
                     0x87,0x06,0x11,0] # exchange AX with odd word
            checks=[{'es':0xbeef,'ip':2},{'cx':0xbeef,'ip':4},{'ss':0xbeef,'ip':6},{'dx':0xbeef,'ip':8},
                    {'bx':0,'ip':12},{'ip':18},{'ax':0x1234,'ip':22}]
            cpu.load(regs,program_ram(regs,program));expected=dict(regs)
            for change in checks:
                expected.update(change);cpu.one()
                assert cpu.regs==expected and not cpu.output['fault'],(cpu.regs,expected)
            assert operand_bytes(cpu.bus)==[['W',0x20011,0x34],['W',0x20012,0x12],
                                           ['R',0x20011,0x34],['R',0x20012,0x12],
                                           ['W',0x20011,0xef],['W',0x20012,0xbe]]
            assert cpu.memory.memory[0x20011]==0xef and cpu.memory.memory[0x20012]==0xbe
            results.append({'name':'segments-lea-no-access-immediate-store-odd-exchange','latency':latency,'instructions':len(checks),'status':'pass'})
        finally:cpu.close()
    return results
