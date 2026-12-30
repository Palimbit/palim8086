# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the complete CPU-only laboratory; no system, board or guest firmware."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,hashlib,json,subprocess,time
from pathlib import Path
from run_cpu_eu import RTL
import compact_lockstep
import reference_lockstep

SOURCES=RTL+['rtl/cpu/palim8288.sv','rtl/cpu/palim8086_maximum.sv',
 'rtl/cpu/palim8284.sv','rtl/cpu/palim8086_inputs.sv','rtl/cpu/palim8086_frontend.sv',
 'rtl/cpu/palim8086_isolated.sv','sim/cpu_isolated_test.cpp','sim/cpu_bios_test.cpp','sim/pc1512_early_board.hpp','tools/run_cpu_isolated.py']
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True,type=Path)
 p.add_argument('--harness',choices=['common','bios'],default='common')
 p.add_argument('--execution-unit',choices=compact_lockstep.MODES,default='standard',help='compact: COMPACT_EXECUTION_UNIT=1; lockstep: both units, compared on every clock')
 p.add_argument('--reference',type=Path,help='folder with the RTL of a reference revision: this tree (standard or compact unit) is compared with it on every clock; a difference writes lockstep-difference.txt in the output folder')
 p.add_argument('--negative',choices=['address-drive','input-sync','ready-sync','queue-pop','reset-recovery']);a=p.parse_args()
 if a.reference and a.execution_unit not in ('standard','compact'):p.error('--reference compares the standard or the compact unit')
 out=a.output.resolve()
 if out.exists() or not out.is_relative_to((ROOT/'build').resolve()):p.error('output must be new under build/')
 out.mkdir(parents=True);paths=[]
 names=SOURCES+([compact_lockstep.COMPACT] if a.execution_unit!='standard' else [])
 if a.harness=='bios' and a.negative:p.error('BIOS harness does not support laboratory mutations')
 result={'schema':'pc1512-cpu-isolated-build-v1','source_sha256':{n:sha(ROOT/n) for n in names},'negative':a.negative,'steps':[],
         'harness':a.harness,'VDU_SDRAM_modified':False,'integrated_into_system':False,'production_CPU_selected':False,'physical_NMOS_observed':False}
 if a.execution_unit!='standard':result['execution_unit']=a.execution_unit
 for n in names:
  dest=out/'source-snapshot'/n;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes((ROOT/n).read_bytes())
  if n.endswith('.sv'):paths.append(dest)
 if a.negative:
  file,old,new={
    'address-drive':('palim8086_maximum.sv',"? 16'hffff : 16'h0000;","? 16'h0000 : 16'h0000;"),
    'input-sync':('palim8086_inputs.sv','intr<=intr_first;nmi<=nmi_first;test_busy<=test_first;','intr<=intr_pin;nmi<=nmi_pin;test_busy<=test_pin;'),
    'ready-sync':('palim8284.sv','async_mode || ready_first',"1'b1"),
    'queue-pop':('palim8086_queue.sv','if (pop) rd <= advance(rd, 1);','if (pop) rd <= advance(rd, 2);'),
    'reset-recovery':('palim8086_inputs.sv','recovery<=RECOVERY_CLOCKS[3:0];','recovery<=1;')}[a.negative]
  target=next(q for q in paths if q.name==file);text=target.read_text(encoding='utf-8');assert text.count(old)==1
  target.write_text(text.replace(old,new),encoding='utf-8')
 result['compiled_rtl_sha256']={q.name:sha(q) for q in paths}
 if a.reference:
  extra,top=reference_lockstep.arguments(a.execution_unit,'palim8086_isolated',out,paths,a.reference.resolve())
  result['reference']={'compared':'every output of palim8086_isolated with the reference, on every clock edge of EFI','rtl_sha256':{q.name:sha(q) for q in extra[3:]}}
 else:extra,top=compact_lockstep.arguments(a.execution_unit,'palim8086_isolated',out,paths)
 commands=[('verilate',[VL/('bin/verilator_bin.exe' if __import__('os').name=='nt' else 'bin/verilator'),'--cc','--exe','--assert','-Wall','-Wno-fatal',
   '--top-module',top,'--Mdir','obj_dir','-CFLAGS',CXXFLAGS,
   *extra,*paths,out/('source-snapshot/sim/cpu_bios_test.cpp' if a.harness=='bios' else 'source-snapshot/sim/cpu_isolated_test.cpp')]),
  ('compile',[MAKE,'-C','obj_dir','-f','Vpalim8086_isolated.mk','-j4'])]
 for name,command in commands:
  start=time.monotonic()
  with (out/(name+'.log')).open('wb') as log:r=subprocess.run(list(map(str,command)),cwd=out,env=ENV,stdout=log,stderr=subprocess.STDOUT,timeout=240)
  result['steps'].append({'name':name,'command':list(map(str,command)),'exit_code':r.returncode,'seconds':time.monotonic()-start,'log_sha256':sha(out/(name+'.log'))})
  print(name,r.returncode,flush=True)
  if r.returncode:break
 result['passed']=len(result['steps'])==2 and all(s['exit_code']==0 for s in result['steps'])
 exe=out/executable('obj_dir/Vpalim8086_isolated')
 if exe.is_file():result['executable_sha256']=sha(exe)
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
 return int(not result['passed'])
if __name__=='__main__':raise SystemExit(main())
