# SPDX-License-Identifier: GPL-3.0-or-later
"""Build and test isolated maximum-mode pins; no system/VDU/SDRAM integration."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,json,hashlib,subprocess,time
from pathlib import Path
from run_cpu_eu import VL,ENV,RTL,ROOT
import compact_lockstep
import reference_lockstep

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True,type=Path)
 p.add_argument('--negative',choices=['no-ad','invert-bhe','ignore-hold','wrong-io-command','inta-lock','inta-bhe','ready-bypass','ready-direct-ignored','no-return-dead','new-request-t4'])
 p.add_argument('--execution-unit',choices=compact_lockstep.MODES,default='standard',help='compact: COMPACT_EXECUTION_UNIT=1; lockstep: both units, compared on every clock')
 p.add_argument('--reference',type=Path,help='folder with the RTL of a reference revision: this tree (standard or compact unit) is compared with it on every clock; with --negative the run passes only if the comparison stops it')
 a=p.parse_args();out=a.output.resolve();assert not out.exists() and out.is_relative_to((ROOT/'build').resolve());out.mkdir(parents=True)
 names=RTL+['rtl/cpu/palim8288.sv','rtl/cpu/palim8086_maximum.sv','sim/cpu_maximum_test.cpp','tools/run_cpu_maximum.py']
 paths=[ROOT/n for n in names[:6]]
 r={'source_sha256':{n:sha(ROOT/n) for n in names},'negative':a.negative,'steps':[],'hardware':False,'VDU_SDRAM':False}
 for n in names:
  dest=out/'source-snapshot'/n;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes((ROOT/n).read_bytes())
 if a.negative:
  original=paths[-1].read_text()
  old,new={'no-ad':("? 16'hffff : 16'h0000;","? 16'h0000 : 16'h0000;"),
    'invert-bhe':('!bus_lanes[1]', 'bus_lanes[1]'),
    'ignore-hold':('wire hold_bus=held || exchange_dead || can_grant;','wire hold_bus=1\'b0;'),
    'wrong-io-command':('.iorc_n(iorc_n)', '.iorc_n()'),
    'inta-lock':('inta_sequence ? inta_pin_lock : bus_lock','bus_lock'),
    'inta-bhe':("bus_kind==5 && !second_inta ? 1'b0 : !bus_lanes[1]",'!bus_lanes[1]'),
    'ready-bypass':(') ? ready : ready_sampled;', ') ? ready : ready;'),
    'ready-direct-ignored':('(READY_PRE_SYNCHRONIZED || ready_direct)', '(READY_PRE_SYNCHRONIZED)'),
    'no-return-dead':('held<=0;release_armed<=0;exchange_dead<=1;', 'held<=0;release_armed<=0;exchange_dead<=0;'),
    'new-request-t4':('phase==5 && (late0 || !pending0)', 'phase==5 && late0')}[a.negative]
  assert original.count(old)==1
  m=out/'mutated.sv';m.write_text(original.replace(old,new));paths[-1]=m
 if a.execution_unit!='standard':
  r['execution_unit']=a.execution_unit;paths.append(ROOT/compact_lockstep.COMPACT);r['source_sha256'][compact_lockstep.COMPACT]=sha(paths[-1])
 if a.reference:
  assert a.execution_unit in ('standard','compact'),'--reference compares the standard or the compact unit'
  extra,top=reference_lockstep.arguments(a.execution_unit,'palim8086_maximum',out,paths,a.reference.resolve())
  r['reference']={'compared':'every output of palim8086_maximum with the reference, on every clock','rtl_sha256':{q.name:sha(q) for q in extra[3:]}}
 else:extra,top=compact_lockstep.arguments(a.execution_unit,'palim8086_maximum',out,paths)
 r['compiled_rtl_sha256']={p.name:sha(p) for p in paths}
 commands=[('verilate',[VL/('bin/verilator_bin.exe' if __import__('os').name=='nt' else 'bin/verilator'),'--cc','--exe','--assert','-Wall','-Wno-fatal','--top-module',top,'--Mdir','obj_dir','-CFLAGS',CXXFLAGS,*extra,*paths,ROOT/names[6]]),
   ('compile',[MAKE,'-C','obj_dir','-f','Vpalim8086_maximum.mk','-j4'])]
 (out/'traces').mkdir()
 commands.append(('test',[out/executable('obj_dir/Vpalim8086_maximum'),out/'traces']))
 for name,command in commands:
  start=time.monotonic()
  with (out/(name+'.log')).open('wb') as log:result=subprocess.run(list(map(str,command)),cwd=out,env=ENV,stdout=log,stderr=subprocess.STDOUT,timeout=180)
  r['steps'].append({'name':name,'command':list(map(str,command)),'exit_code':result.returncode,'seconds':time.monotonic()-start,'sha256':sha(out/(name+'.log'))})
  print(name,result.returncode,flush=True)
  if result.returncode:break
 r['passed']=len(r['steps'])==3 and ((r['steps'][-1]['exit_code']!=0) if a.negative else r['steps'][-1]['exit_code']==0)
 if a.reference:
  r['reference']['difference_seen']=reference_lockstep.difference_seen(out)
  r['passed']=r['passed'] and r['reference']['difference_seen']==bool(a.negative)
 (out/'result.json').write_text(json.dumps(r,indent=2)+'\n');return int(not r['passed'])
if __name__=='__main__':raise SystemExit(main())
