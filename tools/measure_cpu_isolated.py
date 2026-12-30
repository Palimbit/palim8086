# SPDX-License-Identifier: GPL-3.0-or-later
"""Fit the isolated CPU+8284/inputs+8288 at24MHz EFI; virtual I/O only."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,hashlib,json,shutil,subprocess,time,re
from pathlib import Path
from run_cpu_isolated import SOURCES
from measure_cpu_eu import ROOT,QB

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def ports(header):
 result=[]
 for line in header.splitlines():
  found=re.match(r'\s*(?:input|output)\s+(?:wire|reg)\s*(?:\[[^]]+\])?\s*(.*)',line)
  if found:result.extend(name.strip() for name in found[1].rstrip(',').split(','))
 return result
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--device',required=True,choices=['EP4CE22F17C8','EP4CE55F23C8']);p.add_argument('--output',required=True,type=Path);a=p.parse_args()
 out=a.output.resolve()
 if out.exists() or not out.is_relative_to((ROOT/'build').resolve()):p.error('new output under build/ required')
 out.mkdir(parents=True);names=[n for n in SOURCES if n.endswith('.sv')]
 for n in names:shutil.copyfile(ROOT/n,out/Path(n).name)
 header=(ROOT/'rtl/cpu/palim8086_isolated.sv').read_text(encoding='utf-8').split(');')[0]
 qsf=f'''set_global_assignment -name FAMILY "Cyclone IV E"
set_global_assignment -name DEVICE {a.device}
set_global_assignment -name TOP_LEVEL_ENTITY palim8086_isolated
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY reports
set_global_assignment -name NUM_PARALLEL_PROCESSORS 2
set_global_assignment -name SDC_FILE probe.sdc
set_global_assignment -name VERILOG_MACRO "SYNTHESIS=1"
'''
 qsf+=''.join(f'set_global_assignment -name SYSTEMVERILOG_FILE {Path(n).name}\n' for n in names)
 qsf+=''.join(f'set_instance_assignment -name VIRTUAL_PIN ON -to {name}\n' for name in ports(header) if name!='efi')
 (out/'probe.qpf').write_text('PROJECT_REVISION = "probe"\n',encoding='utf-8');(out/'probe.qsf').write_text(qsf,encoding='utf-8')
 (out/'probe.sdc').write_text('''create_clock -name efi -period 41.667 [get_ports efi]
create_generated_clock -name cpu -source [get_ports efi] -edges {1 3 7} [get_registers {frontend|clock_generator|cpu_clk}]
create_generated_clock -name peripheral -source [get_ports efi] -divide_by 6 [get_registers {frontend|clock_generator|pclk}]
derive_clock_uncertainty
''',encoding='utf-8')
 (out/'timing.tcl').write_text('''project_open probe
create_timing_netlist
read_sdc
update_timing_netlist
report_clocks -file clocks.txt
report_clock_transfers -file clock-transfers.txt
report_timing -setup -npaths 5 -detail summary -file internal-setup.txt
report_timing -hold -npaths 5 -detail summary -file internal-hold.txt
report_ucp -file unconstrained.txt
delete_timing_netlist
project_close
''',encoding='utf-8')
 result={'schema':'pc1512-isolated-cpu-fit-v1','device':a.device,'top':'palim8086_isolated',
  'source_sha256':{n:sha(ROOT/n) for n in names+['tools/measure_cpu_isolated.py']},'steps':[],
  'external_paths_qualified':False,'physical_NMOS_observed':False,'VDU_SDRAM_modified':False,'board_programmed':False,'production_CPU_selected':False}
 for tool in ('map','fit','sta'):
  cmd=[QB/('quartus_'+tool+'.exe')]+(['-t','timing.tcl'] if tool=='sta' else ['probe']);start=time.monotonic()
  with (out/(tool+'.log')).open('wb') as log:r=subprocess.run(list(map(str,cmd)),cwd=out,stdout=log,stderr=subprocess.STDOUT,timeout=360)
  result['steps'].append({'name':tool,'command':list(map(str,cmd)),'exit_code':r.returncode,'seconds':time.monotonic()-start,'log_sha256':sha(out/(tool+'.log'))})
  print(a.device,tool,r.returncode,flush=True)
  if r.returncode:break
 result['passed']=len(result['steps'])==3 and all(s['exit_code']==0 for s in result['steps'])
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
 return int(not result['passed'])
if __name__=='__main__':raise SystemExit(main())
