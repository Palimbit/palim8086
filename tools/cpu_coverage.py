# SPDX-License-Identifier: GPL-2.0-or-later
"""Decode admission matrix, distinct from architectural or physical coverage."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,gzip,hashlib,json
from collections import Counter
from pathlib import Path
from cpu_eu import initial
from cpu_isolated import ram,execute
from run_cpu_eu import ROOT

PREFIXES={0x26,0x2e,0x36,0x3e,0xf0,0xf1,0xf2,0xf3}
MODRM={op for base in range(0,0x40,8) for op in range(base,base+4)}|set(range(0x80,0x90))|{0xc4,0xc5,0xc6,0xc7}|set(range(0xd0,0xd4))|set(range(0xd8,0xe0))|{0xf6,0xf7,0xfe,0xff}
ALIASES={0x0f,0x82,0xc0,0xc1,0xc8,0xc9,0xd6}|set(range(0x60,0x70))

def classify(opcode,modrm=None):
    if type(opcode) is not int or not 0<=opcode<256:raise ValueError('invalid opcode')
    if opcode in PREFIXES:
        if modrm is not None:raise ValueError('prefix has no ModR/M')
        return 'prefix'
    if (opcode in MODRM)!=(modrm is not None):raise ValueError('ModR/M presence mismatch')
    if modrm is not None:
        if type(modrm) is not int or not 0<=modrm<256:raise ValueError('invalid ModR/M')
        mode,reg=modrm>>6,(modrm>>3)&7
        if mode==3 and (opcode in (0x8d,0xc4,0xc5) or opcode==0xff and reg in (3,5)):
            return 'unsupported-local'
        if opcode==0xfe and reg>=2:return 'unsupported-local'
        if opcode in (0x8f,0xc6,0xc7) and reg!=0:return 'accepted-unqualified-encoding'
        if (opcode in (0x8c,0x8e) and reg>=4 or opcode==0x8e and reg==1 or
            opcode in (0xf6,0xf7) and reg==1 or opcode in (0xd0,0xd1,0xd2,0xd3) and reg==6 or opcode==0xff and reg==7):
            return 'selected-alias'
    return 'selected-alias' if opcode in ALIASES else 'documented-form'

def probe(opcode,modrm=None):
    regs=initial(ax=0x100,bx=0x100,cx=1,dx=0,bp=0x100,si=0x10,di=0x20)
    code=[opcode]
    if modrm is not None:
        code.append(modrm);mode=modrm>>6
        if mode==0 and modrm&7==6:code += [1,1]
        elif mode==1:code += [1]
        elif mode==2:code += [1,1]
    code += [0x90] if opcode in PREFIXES else [1,0,0,0,0,0,0,0,0x90,0xf4]
    return dict(id=f'decode-{opcode:02X}'+(f'-{modrm:02X}' if modrm is not None else ''),
                regs=regs,ram=ram(regs,code),count=1,query=[],opcode=opcode,modrm=modrm,classification=classify(opcode,modrm))

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--executable',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();out=a.output.resolve()
    if out.exists() or not out.is_relative_to((ROOT/'build').resolve()):p.error('new output under build/ required')
    out.mkdir(parents=True)
    cases=[probe(op,mr) for op in range(256) for mr in (range(256) if op in MODRM else [None])]
    entries=[];errors=[];clock_checks=0
    with (out/'observations.jsonl.gz').open('wb') as stream:
      with gzip.GzipFile(filename='',mode='wb',fileobj=stream,mtime=0) as zipped:
       for index in range(0,len(cases),512):
        batch=cases[index:index+512];actual=execute(a.executable,batch)
        for case,got in zip(batch,actual):
            rejected=not got['passed'] and got.get('error','').startswith('unsupported opcode ')
            want_rejection=case['classification']=='unsupported-local'
            passed=rejected if want_rejection else got['passed']
            entry={k:case[k] for k in ('id','opcode','modrm','classification')}
            entry.update(observed='unsupported-local' if rejected else 'retired' if got['passed'] else 'failed',passed=passed)
            if not passed:errors.append(dict(entry,error=got.get('error','unexpected retirement')))
            entries.append(entry);clock_checks+=got.get('queue_checks',0)
            zipped.write((json.dumps({'case':case,'actual':got,'admission':entry},separators=(',',':'))+'\n').encode('utf-8'))
        print('decode forms',len(entries),'errors',len(errors),flush=True)
    selection=json.loads((ROOT/'verification/8086/timing-full-selection.json').read_text(encoding='utf-8'))
    files=[name for group in selection.values() for name in group]
    rows=[]
    for op in range(256):
        group=[entry for entry in entries if entry['opcode']==op]
        native=[name for name in files if int(name.split('.')[0],16)==op]
        rows.append({'opcode':f'{op:02X}','is_prefix':op in PREFIXES,'has_modrm':op in MODRM,
            'admission_forms':len(group),'classifications':dict(Counter(e['classification'] for e in group)),
            'admission_failures':[e['id'] for e in group if not e['passed']],
            'native_CMOS_files':native,'native_CMOS_cases_previously_passed':2000*len(native),
            'native_CMOS_coverage':'previous architecture/operand/bus/queue/duration regression' if native else 'no standalone SST file; directed/alias coverage separate',
            'architecture_all_modrm_proven':False,'physical_NMOS_qualified':False})
    result={'schema':'pc1512-8086-decode-coverage-v1','base_commit':'27cce0ff4cfd4142c96ddd4eb96e4b762d8a8c9a',
      'executable_sha256':hashlib.sha256(a.executable.read_bytes()).hexdigest(),
      'source_sha256':{n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in ('tools/cpu_coverage.py','tools/cpu_isolated.py','rtl/cpu/palim8086_eu.sv')},
      'primary_bytes':256,'modrm_opcodes':len(MODRM),'admission_cases':len(entries),'classification_counts':dict(Counter(e['classification'] for e in entries)),
      'queue_property_clocks':clock_checks,'rows':rows,'errors':errors,'passed':not errors,
      'observations_sha256':hashlib.sha256((out/'observations.jsonl.gz').read_bytes()).hexdigest(),
      'limits':['Admission means retires or explicitly reports local unsupported; no invented #UD',
                'Accepted unqualified group encodings are prototype observations,not NMOS silicon claims',
                'No blanket functional proof for all ModR/M or prefix combinations; native CMOS and directed evidence remain separate',
                '646000 previous native cases retained only if exact CPU RTL hashes still match'],
      'VDU_SDRAM_modified':False,'production_CPU_selected':False}
    (out/'result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:result[k] for k in ('admission_cases','classification_counts','passed')}),flush=True)
    return int(not result['passed'])
if __name__=='__main__':raise SystemExit(main())
