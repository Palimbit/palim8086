# SPDX-License-Identifier: GPL-2.0-or-later
"""Shared-bank CPU laboratory and reproducible functional program reference.

CoreMach is an independently executed 8088 functional reference, never a
16-bit bus, prefetch, NMOS timing or undefined-flags oracle. No expected state
is passed into the subject after its initial state and RAM.
"""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
from pathlib import Path
import json,subprocess,random,hashlib
from cpu_common import REGISTERS,compare,request
from cpu_coremach import encode as reference_encode,decode as reference_decode
from cpu_eu import initial
from run_cpu_eu import ENV


def encode(case):
    values=[case['id'],case.get('delay',0),case.get('async',0),case.get('phase',0),case.get('scenario',0),
            case.get('limit',200000),case.get('count',0),len(case['ram']),len(case.get('query',[]))]
    values.extend(case['regs'][name] for name in REGISTERS)
    values.extend(value for pair in case['ram'] for value in pair)
    values.extend(case.get('query',[]))
    return ' '.join(map(str,values))+'\n'


def execute(executable,cases):
    run=subprocess.run([str(Path(executable).resolve())],input=''.join(encode(c) for c in cases),
                       text=True,capture_output=True,env=ENV,timeout=240)
    if run.returncode:raise RuntimeError('isolated executable: '+str(run.returncode)+': '+run.stderr[-1600:])
    observations=[json.loads(line) for line in run.stdout.splitlines()]
    if len(observations)!=len(cases) or [o['id'] for o in observations]!=[c['id'] for c in cases]:
        raise ValueError('missing,extra or reordered isolated results')
    return observations


def ram(regs,program,extra=()):
    memory={(((regs['cs']<<4)+((regs['ip']+i)&65535))&1048575):b for i,b in enumerate(program)}
    memory.update(dict(extra))
    return sorted([a,b] for a,b in memory.items())


def directed_cases():
    cases=[]
    for delay in (0,1,7):
      for async_mode in (0,1):
       for phase in range(6):
        for scenario in range(13):
            regs=initial(ax=0x1234,bx=0,flags=0xf202)
            program=[0x90]*20+[0xf4]
            extra=[];query=[]
            if scenario in (1,2,4,8):
                # Handler increments BX then IRET. Scenario8 admits an NMI
                # during this INTR handler's REP, with a separate vector.
                vector=2 if scenario in (2,4) else 0x20
                extra += [[vector*4,0x10],[vector*4+1,0],[vector*4+2,0],[vector*4+3,0x50],
                          [0x50010,0x43],[0x50011,0xcf]]
                query=list(range(0x37ffa,0x38000))
                if scenario==8:
                    isr=[0x43,0xb9,8,0,0xf3,0xa4,0xcf]
                    extra=[pair for pair in extra if pair[0] not in (0x50010,0x50011)]
                    extra += [[0x50010+i,b] for i,b in enumerate(isr)]
                    extra += [[8,0x30],[9,0],[10,0],[11,0x50],[0x50030,0x42],[0x50031,0xcf]]
            if scenario in (3,4):program=[0x9b,0x90,0xf4]
            if scenario in (5,6):
                program=([0xf0] if scenario==6 else [])+[0x01,0x06,0x01,0x01,0xf4]
                extra += [[0x20101,1]];query=[0x20101,0x20102]
            if scenario==7:
                program=[0xa3,0x01,0x01,0xf4]
                extra += [[0xffff0,0xb8],[0xffff1,0xfe],[0xffff2,0xca],[0xffff3,0xf4]]
                query=[0x20101,0x20102]
            if scenario==0:
                # odd memory/IO words at segment and port wrap, with immediateIO
                program=[0xa3,0xff,0xff,0xb8,0,0,0xa1,0xff,0xff,0xba,0xff,0xff,0xef,0xed,0xe6,0x20,0xe4,0x20,0xf4]
                query=[0x2ffff,0x20000]
            if scenario in (9,10):
                target=11 if scenario==9 else 13
                program=[0xb0,0x48,0xb9,0xff,0,0xd3,0xe3,0x2e,0xa2,target,0]+([] if scenario==9 else [0xeb,0])+[0x40,0xf4]
                query=[0x10000+target]
            if scenario==11:
                program=[0x26,0x3e]*12+[0xa1,0,1,0xf4]
                extra += [[0x20100,0xef],[0x20101,0xbe],[0x40100,0x34],[0x40101,0x12]]
            if scenario==12:
                regs['flags']=0xf102;program=[0x90,0x90,0xf4]
                handler=[0x55,0x89,0xe5,0x81,0x66,6,0xff,0xfe,0x5d,0x42,0xcf]
                extra += [[4,0x10],[5,0],[6,0],[7,0x50]]+[[0x50010+i,b] for i,b in enumerate(handler)]
            cases.append(dict(id=f'combined-s{scenario}-w{delay}-a{async_mode}-p{phase}',regs=regs,
                ram=ram(regs,program,extra),query=query,delay=delay,async_=async_mode,
                scenario=scenario,phase=phase,**{'async':async_mode}))
    return cases


def check_directed(case,observation):
    if not observation['passed']:return [observation['error']]
    errors=[];regs=dict(zip(REGISTERS,observation['regs']));s=case['scenario'];memory=dict(observation['ram'])
    def require(condition,message):
        if not condition:errors.append(message)
    require(observation['checked_clocks']>0 and observation['queue_checks']==observation['checked_clocks'],'properties not exercised')
    if s==0:
        require(regs['ax']==0x1234 and memory=={0x2ffff:0x34,0x20000:0x12},'memory/IO wrap result')
        require(observation['IO_reads']==3 and observation['IO_writes']==3,'IO lanes not exercised')
    if s in (1,2,4,8):
        require(regs['bx']==1 and regs['sp']==0x8000 and regs['cs']==0x1000,'handler/IRET result')
        require(observation['events']==(2 if s==8 else 1) and observation['acks']==(2 if s in (1,8) else 0),'external interrupt entry count')
        if s==8:require(regs['dx']==1,'nested NMI did not execute')
    if s in (3,4):require(len(observation['retire'])==(3 if s==3 else 5),'WAIT/IRET retirement count')
    if s in (5,6):
        require(observation['grants']==1,'RQ/GT did not grant and resume')
        require(memory=={0x20101:0x35,0x20102:0x12},'RMW after bus ownership return')
    if s==7:
        require(observation['reset_pulses']==1 and regs['cs']==0xffff and regs['ip']==4 and regs['ax']==0xcafe,'warm reset/recovery/boot vector')
    if s in (9,10):require(regs['ax']==(0x1249 if s==9 else 0x1247) and list(memory.values())==[0x48],'self modifying queue/redirect semantics')
    if s==11:require(regs['ax']==0xbeef,'long prefix chain/last segment override')
    if s==12:require(regs['dx']==1 and regs['flags']==0xf002 and regs['sp']==0x8000 and observation['events']==1,'TF clear in saved frame/IRET')
    return errors


def sst_case(case,delay=0,async_mode=0):
    inputs=request(case)
    return dict(id=case['id'],regs=inputs['initial']['regs'],ram=inputs['initial']['ram'],
                query=[a for a,_ in case['expected']['ram']],count=1,delay=delay,**{'async':async_mode})


def sst_compare(case,observed):
    observation={'schema':'pc1512-cpu-observation-v1','id':case['id'],'test_hash':case['source']['test_hash'],
                 'status':'ok' if observed['passed'] else 'error','layers':['architecture','operand_bytes'],
                 'regs':dict(zip(REGISTERS,observed.get('regs',[]))), 'ram':observed.get('ram',[]),
                 'operand_bytes':observed.get('operand_bytes',[])}
    return compare(case,observation)


def program(seed,block_count=128,blocks=None):
    rng=random.Random(seed)
    regs=initial(**{name:rng.randrange(65536) for name in ('ax','bx','cx','dx','bp','si','di')},flags=0xf002|(seed&1))
    usable=(0,1,2,3,5,6,7)
    if blocks is None:
        blocks=[]
        for _ in range(block_count):
            choice=rng.randrange(12);dest=rng.choice(usable);source=rng.choice(usable);value=rng.randrange(65536)
            if choice==0:block=[0xb8+dest,value&255,value>>8]
            elif choice in (1,2):
                operation=rng.choice((0,1,2,3,4,5,6,7))
                block=([0x01+8*operation,0xc0+8*source+dest] if choice==1 else
                       [0x81,0xc0+8*operation+dest,value&255,value>>8])
            elif choice==3:block=[0x40+dest,0x48+source]
            elif choice==4:block=[0x87,0xc0+8*source+dest]
            elif choice==5:block=[0x50+source,0x58+dest]
            elif choice==6:
                address=rng.choice((0x100,0x101,0xffff));block=[0xa3,address&255,address>>8,0xa1,address&255,address>>8]
            elif choice==7:block=[0x39,0xc0+8*dest+dest,0x74,3,0xb8,value&255,value>>8]
            elif choice==8:block=[0xe8,2,0,0xeb,2,0x40,0xc3]
            elif choice==9:block=[0xd1,0xc0+8*rng.choice((4,5,7))+dest]
            elif choice==10:block=[0xb9,3,0,0xbe,0,2,0xbf,0,3,0xf3,0xa5]
            else:
                # DIV leaves arithmetic FLAGS undefined. Define them before
                # another block can read carry/condition flags; no tainted
                # register result is hidden by a FLAGS-only comparison mask.
                block=[0xb8,value&255,value>>8,0xbb,5,0,0xba,0,0,0xf7,0xf3,0x05,0,0]
            blocks.append(block)
    code=[b for block in blocks for b in block]+[0xf4]
    extra=[[0x20200+i,rng.randrange(256)] for i in range(32)]
    # Map every generated instruction boundary to a defined-flags update.
    metadata={};offset=0
    for block in blocks+[[0xf4]]:
        index=0
        while index<len(block):
            op=block[index];length=1;defined=0;undefined=0;reads=0
            if 0xb8<=op<=0xbf:length=3
            elif op in (0x01,0x09,0x11,0x19,0x21,0x29,0x31,0x39):
                length=2;defined=0x8c5 if op in (9,0x21,0x31) else 0x8d5;undefined=0x10 if op in (9,0x21,0x31) else 0
                reads=1 if op in (0x11,0x19) else 0
            elif op==0x81:
                length=4;logic=((block[index+1]>>3)&7) in (1,4,6);defined=0x8c5 if logic else 0x8d5;undefined=0x10 if logic else 0
                reads=1 if ((block[index+1]>>3)&7) in (2,3) else 0
            elif op==0x05:length=3;defined=0x8d5
            elif 0x40<=op<=0x4f:defined=0x8d4
            elif op==0x87:length=2
            elif op in (0xa1,0xa3,0xe8):length=3
            elif op in (0x74,0xeb):length=2;reads=0x40 if op==0x74 else 0
            elif op==0xd1:length=2;defined=0x8c5;undefined=0x10
            elif op==0xf3:length=2
            elif op==0xf7:length=2;undefined=0x8d5
            metadata[offset+index]={'opcode':op,'defined':defined,'undefined':undefined,'reads_flags':reads}
            index+=length
        offset+=len(block)
    return dict(id=f'seed-{seed}',seed=seed,regs=regs,ram=ram(regs,code,extra),code=code,metadata=metadata,blocks=blocks)


def reference_program(runner,case):
    process=subprocess.Popen([str(Path(runner).resolve()),'--model','intel-8088'],stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1,env=ENV)
    states=[];masks=[];transfers=[];memory={};registers=dict(case['regs']);mask=65535
    try:
        for step in range(10000):
            offset=(registers['ip']-case['regs']['ip'])&65535
            if offset not in case['metadata']:raise ValueError('reference escaped generated instruction boundaries')
            info=case['metadata'][offset]
            if info.get('reads_flags',0)&~mask:
                raise ValueError('generated instruction consumes undefined FLAGS')
            vector={'id':f"{case['id']}-{step}",'source':{'test_hash':str(step)},'initial':{'regs':registers,'ram':case['ram'] if not step else []},'expected':{'ram':[]}}
            process.stdin.write(reference_encode(vector).split('\nQ')[0]+'\n');process.stdin.flush()
            line=process.stdout.readline()
            if not line:raise RuntimeError('reference stopped: '+process.stderr.read()[:700])
            actual=reference_decode(vector,line)
            # BM_STATUS_IDLE=1 is the successful terminal HLT, not a CPU fault.
            terminal_halt=info['opcode']==0xf4 and line.split()[1]=='1'
            if actual['status']!='ok' and not terminal_halt:raise RuntimeError(f"reference rejected step{step} IP{offset:04x} opcode{info['opcode']:02x}: "+line[:150])
            registers=actual['regs'];states.append([registers[n] for n in REGISTERS])
            mask=(mask|info['defined'])&~info['undefined'];masks.append(mask)
            transfers.extend(actual['operand_bytes'])
            for kind,address,value in actual['operand_bytes']:
                if kind=='W':memory[address]=value
            if info['opcode']==0xf4:break
        else:raise RuntimeError('reference program watchdog')
    finally:
        process.stdin.write('Q\n');process.stdin.close();process.wait(timeout=5)
        stderr=process.stderr.read();process.stdout.close();process.stderr.close()
        if process.returncode:raise RuntimeError('reference exit: '+stderr[:700])
    return {'states':states,'flags_masks':masks,'operand_bytes':transfers,'ram':sorted([a,b] for a,b in memory.items())}


def check_program(case,expected,observed):
    if not observed['passed']:return [observed['error']]
    errors=[]
    if len(observed['retire'])!=len(expected['states']):errors.append('retirement count')
    for index,(got,want,mask) in enumerate(zip(observed['retire'],expected['states'],expected['flags_masks'])):
        for reg,(actual,value) in enumerate(zip(got,want)):
            active=mask if REGISTERS[reg]=='flags' else 65535
            if (actual^value)&active:errors.append(f"retire:{index}:register:{REGISTERS[reg]}:{actual:04x}!={value:04x}:mask{active:04x}")
        if len(errors)>=10:break
    if observed['ram']!=expected['ram']:errors.append('final written RAM')
    if observed['operand_bytes']!=expected['operand_bytes']:errors.append('ordered operand bytes')
    return errors


def minimize_failure(blocks,predicate,budget=32):
    """Delete whole local-control blocks, rebuilding all independent inputs.

    Predicate must reproduce the actual DUT/reference failure. Never remove
    raw bytes inside CALL/branch/REP templates or call it a minimal proof.
    """
    current=list(blocks);attempts=0;chunk=max(1,len(current)//2)
    while chunk and attempts<budget:
        index=0;changed=False
        while index<len(current) and attempts<budget:
            candidate=current[:index]+current[index+chunk:]
            attempts+=1
            if candidate and predicate(candidate):current=candidate;changed=True
            else:index+=chunk
        if not changed:chunk//=2
    return {'blocks':current,'attempts':attempts,'budget':budget,'minimality_claimed':False}
