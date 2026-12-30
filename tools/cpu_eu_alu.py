# SPDX-License-Identifier: GPL-2.0-or-later
"""Arithmetic oracle uses integer ranges, separate from RTL bit equations."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
from cpu_eu import Cpu, initial, program_ram
from cpu_eu_data import read_register, write_register
from cpu_common import operand_bytes

def reference(operation,a,b,word,flags):
    modulus=65536 if word else 256
    carry=flags & 1 if operation in (2,3) else 0
    signed=lambda x:x if x<modulus//2 else x-modulus
    subtract=operation in (3,5,7)
    logical=operation in (1,4,6)
    if logical:
        full={1:lambda:a|b,4:lambda:a&b,6:lambda:a^b}[operation]()
        carry_out=overflow=auxiliary=False
    else:
        full=a-b-carry if subtract else a+b+carry
        signed_full=signed(a)-signed(b)-carry if subtract else signed(a)+signed(b)+carry
        carry_out=full<0 if subtract else full>=modulus
        auxiliary=(a%16)-(b%16)-carry<0 if subtract else (a%16)+(b%16)+carry>=16
        overflow=not -modulus//2<=signed_full<modulus//2
    value=full%modulus
    changes={0:carry_out,2:bin(value%256).count('1')%2==0,4:auxiliary,
             6:value==0,7:value>=modulus//2,11:overflow}
    for bit,on in changes.items():flags=(flags & ~(1<<bit)) | (int(on)<<bit)
    return value,flags

def directed_alu(executable,trace_dir):
    results=[]
    vectors=[(0,0),(0,1),(1,0),(15,1),(16,1),(127,1),(128,1),(255,1),
             (0x7fff,1),(0x8000,1),(0xffff,1),(0x8000,0x8000),(0xff,0x80)]
    for latency in (0,1,7):
        dut=Cpu(executable,latency)
        try:
            count=0
            for operation in range(8):
                for word in (0,1):
                    for carry in (0,1):
                        for a,b in vectors:
                            modulus=65536 if word else 256;a%=modulus;b%=modulus
                            regs=initial(ax=a if word else 0x5a00+a,cx=b,flags=0xf602+carry)
                            value,flags=reference(operation,a,b,word,regs['flags'])
                            expected=dict(regs,flags=flags,ip=2)
                            if operation!=7:write_register(expected,0,word,value)
                            program=[operation*8+word,0xc8] # destination AL/AX, source CL/CX
                            dut.load(regs,program_ram(regs,program));dut.one()
                            assert dut.regs==expected and not dut.output['fault'],(operation,word,a,b,carry,dut.regs,expected)
                            assert not operand_bytes(dut.bus);count+=1
            results.append({'name':'independent-alu-ranges-carry-overflow','latency':latency,'instructions':count,'status':'pass'})
            count=0
            for operation in ('inc','dec'):
                for carry in (0,1):
                    for value in (0,1,0x7fff,0x8000,0xffff):
                        regs=initial(ax=value,flags=0xf602+carry)
                        result,flags=reference(0 if operation=='inc' else 5,value,1,True,regs['flags'])
                        flags=(flags & ~1)|carry
                        expected=dict(regs,ax=result,flags=flags,ip=1)
                        dut.load(regs,program_ram(regs,[0x40 if operation=='inc' else 0x48]));dut.one()
                        assert dut.regs==expected and not dut.output['fault'],(operation,value,carry,dut.regs,expected)
                        count+=1
            results.append({'name':'inc-dec-preserve-carry','latency':latency,'instructions':count,'status':'pass'})
            for opcode,operation in ((0x38,7),(0x84,4)):
                regs=initial(ax=0x7f,flags=0xf603)
                _,flags=reference(operation,0x80,0x7f,False,regs['flags'])
                expected=dict(regs,flags=flags,ip=4)
                dut.load(regs,program_ram(regs,[opcode,6,0x11,0])+[[0x20011,0x80]])
                dut.one();assert dut.regs==expected and not dut.output['fault']
                assert dut.memory.memory[0x20011]==0x80 and operand_bytes(dut.bus)==[['R',0x20011,0x80]]
            results.append({'name':'cmp-test-memory-read-only','latency':latency,'instructions':2,'status':'pass'})
        finally:dut.close()
    return results
