# SPDX-License-Identifier: GPL-3.0-or-later
"""Build isolated digital clock/input front end; no board/system integration."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,hashlib,json,subprocess,time
from pathlib import Path
from run_cpu_eu import ROOT,VL,ENV

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True,type=Path)
 p.add_argument('--negative',choices=['duty','ready-stages','input-bypass','reset-recovery']);a=p.parse_args()
 out=a.output.resolve();assert not out.exists() and out.is_relative_to((ROOT/'build').resolve());out.mkdir(parents=True)
 names=['rtl/cpu/palim8284.sv','rtl/cpu/palim8086_inputs.sv','rtl/cpu/palim8086_frontend.sv','sim/cpu_frontend_test.cpp','tools/run_cpu_frontend.py']
 paths=[]
 for n in names:
  q=out/'source-snapshot'/n;q.parent.mkdir(parents=True,exist_ok=True);q.write_bytes((ROOT/n).read_bytes())
  if n.endswith('.sv'):paths.append(q)
 if a.negative:
  index,old,new={'duty':(0,'cpu_clk<=divider==0;','cpu_clk<=divider!=0;'),
   'ready-stages':(0,'async_mode || ready_first',"1'b1"),
   'input-bypass':(1,'intr<=intr_first;nmi<=nmi_first;test_busy<=test_first;','intr<=intr_pin;nmi<=nmi_pin;test_busy<=test_pin;'),
   'reset-recovery':(1,'recovery<=RECOVERY_CLOCKS[3:0];','recovery<=1;')}[a.negative]
  text=paths[index].read_text();assert text.count(old)==1;q=out/'mutated.sv';q.write_text(text.replace(old,new));paths[index]=q
 steps=[];(out/'traces').mkdir()
 commands=[('verilate',[VL/('bin/verilator_bin.exe' if __import__('os').name=='nt' else 'bin/verilator'),'--cc','--exe','--assert','-Wall','-Wno-fatal','--top-module','palim8086_frontend','--Mdir','obj_dir','-CFLAGS',CXXFLAGS,*paths,ROOT/names[3]]),
  ('compile',[MAKE,'-C','obj_dir','-f','Vpalim8086_frontend.mk','-j4']),('test',[out/executable('obj_dir/Vpalim8086_frontend'),out/'traces'])]
 for name,command in commands:
  t=time.monotonic()
  with (out/(name+'.log')).open('wb') as log:r=subprocess.run(list(map(str,command)),cwd=out,env=ENV,stdout=log,stderr=subprocess.STDOUT,timeout=180)
  steps.append({'name':name,'command':list(map(str,command)),'exit_code':r.returncode,'seconds':time.monotonic()-t,'log_sha256':sha(out/(name+'.log'))});print(name,r.returncode,flush=True)
  if r.returncode:break
 passed=len(steps)==3 and bool(steps[-1]['exit_code']!=0 if a.negative else steps[-1]['exit_code']==0)
 result={'passed':passed,'negative':a.negative,'source_sha256':{n:sha(ROOT/n) for n in names},'compiled_rtl_sha256':{q.name:sha(q) for q in paths},'steps':steps,'physical_NMOS_observed':False,'board_integrated':False}
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');return int(not passed)
if __name__=='__main__':raise SystemExit(main())
