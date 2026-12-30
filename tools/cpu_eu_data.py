# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent directed register, word-boundary and reset checks for ADD/MOV."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
from pathlib import Path
from cpu_common import operand_bytes
from cpu_eu import Cpu, initial, program_ram

GPRS=('ax','cx','dx','bx','sp','bp','si','di')

def read_register(regs,code,word):
    return regs[GPRS[code]] if word else (regs[GPRS[code % 4]] // (256 if code>=4 else 1)) % 256

def write_register(regs,code,word,value):
    if word:regs[GPRS[code]]=value
    else:
        name=GPRS[code % 4]
        regs[name]=(regs[name] % 256 + 256*value) if code>=4 else (regs[name]//256*256 + value)

def add_reference(a,b,word,flags):
    bits=16 if word else 8
    modulus=2**bits
    result=(a+b) % modulus
    signed=lambda x: x if x<modulus//2 else x-modulus
    signed_sum=signed(a)+signed(b)
    conditions={0:a+b>=modulus,2:bin(result % 256).count('1') % 2==0,
                4:(a % 16)+(b % 16)>=16,6:result==0,7:result>=modulus//2,
                11:not -modulus//2<=signed_sum<modulus//2}
    for bit,value in conditions.items():
        flags=(flags & ~(1<<bit)) | (int(value)<<bit)
    return result,flags

def shift_auxiliary(kind,value,count,word,flags):
    """AF after a shift or rotate, as the captures of the chips show it."""
    if count==0 or kind<4:return (flags>>4) & 1
    if kind!=4:return 0
    return (value*2**(count-1) % 2**(16 if word else 8))//8 % 2

def directed_shift_auxiliary(executable):
    """AF of every shift and rotate: register and memory, both widths, by one and by CL."""
    results=[]
    for latency in (0,1,7):
        dut=Cpu(executable,latency);count=0
        try:
            for opcode in (0xd0,0xd1,0xd2,0xd3):
                word=opcode & 1
                for kind in range(8):
                    for memory in (0,1):
                        for cl in ((0,1,2,4,5,16,17,40) if opcode & 2 else (1,)):
                            for value in (0x0008,0xfff7,0x5a01):
                                for flags in (0xf002,0xf012):
                                    regs=initial(bx=0x20,cx=cl,dx=value,flags=flags)
                                    data=[[0x20020,value & 255],[0x20021,value>>8]] if memory else []
                                    dut.load(regs,program_ram(regs,[opcode,(7 if memory else 0xc2)+8*kind])+data);dut.one()
                                    expected=shift_auxiliary(kind,value if word else value & 255,cl,word,flags)
                                    assert not dut.output['fault'] and (dut.regs['flags']>>4) & 1==expected,\
                                        ('shift-auxiliary',hex(opcode),kind,memory,cl,hex(value),hex(flags),hex(dut.regs['flags']))
                                    count+=1
        finally:dut.close()
        results.append({'name':'shift-auxiliary-carry','latency':latency,'instructions':count,'status':'pass'})
    return results

def directed_data(executable,trace_dir):
    results=directed_shift_auxiliary(executable)
    for latency in (0,1,7):
        dut=Cpu(executable,latency)
        try:
            # Every ModR/M register selector, both directions and widths.
            # Full architectural state and zero operand traffic checked each time.
            for opcode in (0,1,2,3,0x88,0x89,0x8a,0x8b):
                for reg in range(8):
                    for rm in range(8):
                        regs=initial(ax=0x7fff,cx=0xff80,dx=0x0181,bx=0x8001,
                                     sp=0xabcd,bp=0x5678,si=0xffff,di=0,flags=0xfed7)
                        expected=dict(regs);word=opcode % 2
                        destination,source=(reg,rm) if opcode & 2 else (rm,reg)
                        value=read_register(regs,source,word)
                        if opcode<4:
                            value,expected['flags']=add_reference(read_register(regs,destination,word),value,word,regs['flags'])
                        write_register(expected,destination,word,value);expected['ip']=2
                        dut.load(regs,program_ram(regs,[opcode,0xc0+8*reg+rm]));before=dut.retired_count
                        dut.one()
                        assert not dut.output['fault'] and dut.regs==expected,(hex(opcode),reg,rm,dut.regs,expected)
                        assert dut.retired_count==before+1 and not operand_bytes(dut.bus)
            results.append({'name':'all-add-mov-modrm-registers','latency':latency,'instructions':512,'status':'pass'})
            # Chosen arithmetic edges, immediate forms, preservation of IF/DF/TF.
            vectors=[(0x7f,1),(0xff,1),(0x0f,1),(0x80,0x80),(0,0),(0x55,0xaa),
                     (0x7fff,1),(0xffff,1),(0xff,1),(0x8000,0x8000),(0x5555,0xaaaa)]
            count=0
            for word in (0,1):
                for a,b in vectors:
                    a%=2**(8+8*word);b%=2**(8+8*word)
                    regs=initial(ax=a if word else 0x5a00+a,flags=0xfed7)
                    result,flags=add_reference(a,b,word,regs['flags'])
                    expected=dict(regs,ax=result if word else 0x5a00+result,flags=flags,ip=3 if word else 2)
                    program=[4+word,b % 256]+([b//256] if word else [])
                    dut.load(regs,program_ram(regs,program));dut.one()
                    assert not dut.output['fault'] and dut.regs==expected,(word,a,b,dut.regs,expected)
                    assert not operand_bytes(dut.bus);count+=1
            results.append({'name':'add-immediate-flag-edges','latency':latency,'instructions':count,'status':'pass'})
        finally:dut.close()
        # Word writes at odd offsets, offset wrap and physical 20-bit wrap.
        for name,segment,offset in [('odd',0x2000,0x11),('offset-wrap',0x1234,0xffff),('physical-wrap',0xffff,0xf)]:
            dut=Cpu(executable,latency,Path(trace_dir)/f'data-{name}-{latency}.jsonl')
            try:
                regs=initial(ax=1,ds=segment,flags=0xf602)
                low=((segment<<4)+offset)&0xfffff
                high=((segment<<4)+((offset+1)&0xffff))&0xfffff
                program=[1,6,offset&255,offset>>8,0x8b,0x1e,offset&255,offset>>8,
                         0x89,0x0e,offset&255,offset>>8]
                dut.load(regs,program_ram(regs,program)+[[low,0xff],[high,0xff]])
                expected=dict(regs,ip=4,flags=0xf657)
                dut.one();assert dut.regs==expected and not dut.output['fault']
                expected.update(bx=0,ip=8)
                dut.one();assert dut.regs==expected and not dut.output['fault']
                expected['ip']=12
                dut.one();assert dut.regs==expected and not dut.output['fault']
                assert dut.memory.memory[low]==dut.memory.memory[high]==0
                assert operand_bytes(dut.bus)==[['R',low,255],['R',high,255],['W',low,0],['W',high,0],
                                                ['R',low,0],['R',high,0],['W',low,0],['W',high,0]]
                results.append({'name':'word-add-load-store-'+name,'latency':latency,'instructions':3,'status':'pass'})
            finally:dut.close()
        dut=Cpu(executable,latency,Path(trace_dir)/f'data-reset-split-write-{latency}.jsonl')
        try:
            regs=initial(ax=1,flags=0xf802)
            dut.load(regs,program_ram(regs,[1,6,0x11,0])+[[0x20011,0xff],[0x20012,0]])
            before=dut.retired_count;dut.step(enable=1,start=1)
            for _ in range(500):
                if dut.output['kind']==2 and dut.output['address']==0x20012 and dut.output['phase']==(4 if latency else 2):break
                dut.step(enable=1)
            else:raise AssertionError('second split word write not reached')
            assert dut.memory.memory[0x20011]==0 and dut.memory.memory[0x20012]==0
            assert dut.regs==regs and dut.retired_count==before
            dut.step(reset=1)
            for _ in range(12):dut.step()
            assert dut.memory.memory[0x20011]==0 and dut.memory.memory[0x20012]==0
            assert dut.regs['flags']==0xf002 and dut.regs['cs']==0xffff and dut.regs['ip']==0
            assert dut.retired_count==before and not dut.output['fault']
            results.append({'name':'reset-preserves-completed-first-byte-cancels-second','latency':latency,'instructions':0,'status':'pass'})
        finally:dut.close()
    return results
