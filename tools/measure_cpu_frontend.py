# SPDX-License-Identifier: GPL-3.0-or-later
"""Fit only the standalone digital 24MHz/8MHz CPU front end, with virtual I/O."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse,hashlib,json,shutil,subprocess,time
from pathlib import Path
from measure_cpu_eu import ROOT,QB
NAMES=['rtl/cpu/palim8284.sv','rtl/cpu/palim8086_inputs.sv','rtl/cpu/palim8086_frontend.sv']
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--device',required=True,choices=['EP4CE22F17C8','EP4CE55F23C8']);p.add_argument('--output',required=True,type=Path);a=p.parse_args()
 out=a.output.resolve();assert not out.exists() and out.is_relative_to((ROOT/'build').resolve());out.mkdir(parents=True)
 for n in NAMES:shutil.copyfile(ROOT/n,out/Path(n).name)
 (out/'probe.qpf').write_text('PROJECT_REVISION = "probe"\n')
 ports='power_reset csync res_n rdy1 rdy2 aen1 aen2 async_mode intr_pin nmi_pin test_pin cpu_clk pclk reset_pin ready core_reset intr nmi test_busy'.split()
 qsf=f'set_global_assignment -name FAMILY "Cyclone IV E"\nset_global_assignment -name DEVICE {a.device}\nset_global_assignment -name TOP_LEVEL_ENTITY palim8086_frontend\nset_global_assignment -name PROJECT_OUTPUT_DIRECTORY reports\nset_global_assignment -name NUM_PARALLEL_PROCESSORS 2\nset_global_assignment -name SDC_FILE probe.sdc\nset_global_assignment -name VERILOG_MACRO "SYNTHESIS=1"\n'
 qsf+=''.join(f'set_global_assignment -name SYSTEMVERILOG_FILE {Path(n).name}\n' for n in NAMES)
 qsf+=''.join(f'set_instance_assignment -name VIRTUAL_PIN ON -to {n}\n' for n in ports)
 (out/'probe.qsf').write_text(qsf)
 (out/'probe.sdc').write_text('''create_clock -name efi -period 41.667 [get_ports efi]
create_generated_clock -name cpu -source [get_ports efi] -edges {1 3 7} [get_registers {clock_generator|cpu_clk}]
create_generated_clock -name peripheral -source [get_ports efi] -divide_by 6 [get_registers {clock_generator|pclk}]
derive_clock_uncertainty
''')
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
''')
 result={'device':a.device,'top':'palim8086_frontend','source_sha256':{n:sha(ROOT/n) for n in NAMES+['tools/measure_cpu_frontend.py']},'steps':[],'physical_pads_qualified':False,'VDU_SDRAM_modified':False}
 for tool in ('map','fit','sta'):
  command=[QB/('quartus_'+tool+'.exe')]+(['-t','timing.tcl'] if tool=='sta' else ['probe']);t=time.monotonic()
  with (out/(tool+'.log')).open('wb') as f:r=subprocess.run(list(map(str,command)),cwd=out,stdout=f,stderr=subprocess.STDOUT,timeout=300)
  result['steps'].append({'name':tool,'command':list(map(str,command)),'exit_code':r.returncode,'seconds':time.monotonic()-t,'log_sha256':sha(out/(tool+'.log'))});print(tool,r.returncode,flush=True)
  if r.returncode:break
 result['passed']=len(result['steps'])==3 and all(x['exit_code']==0 for x in result['steps'])
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');return int(not result['passed'])
if __name__=='__main__':raise SystemExit(main())
