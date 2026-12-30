# SPDX-License-Identifier: GPL-3.0-or-later
"""Standalone BIU map/fit/STA at 8 MHz, E22/E55. No assembler/programmer."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ['rtl/cpu/palim8086_queue.sv','rtl/cpu/palim8086_biu.sv']


def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device',required=True,choices=['EP4CE22F17C8','EP4CE55F23C8'])
    parser.add_argument('--output',required=True,type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() or not output.is_relative_to((ROOT/'build').resolve()):
        parser.error('output must be a NEW build directory')
    output.mkdir(parents=True)
    for path in SOURCES: shutil.copyfile(ROOT/path,output/Path(path).name)
    scalar = ['fetch_completing','response_early','response_early_ready','op_reserve','op_inta','reset','prefetch_enable','redirect','eu_take','eu_valid','op_valid','op_ready','op_write','op_io','op_word',
              'response_valid','response_ready','bus_valid','bus_cancel','bus_complete']
    vectors = ['response_early_data','redirect_cs','redirect_ip','eu_byte','queue_count','queue_contents','code_cs','consume_ip','fetch_ip',
               'op_segment','op_offset','op_data','response_data','bus_kind','bus_address','bus_lanes','bus_data','phase','bus_read_data']
    (output/'probe.qpf').write_text('PROJECT_REVISION = "probe"\n')
    qsf = f'''set_global_assignment -name FAMILY "Cyclone IV E"
set_global_assignment -name DEVICE {args.device}
set_global_assignment -name TOP_LEVEL_ENTITY palim8086_biu
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY reports
set_global_assignment -name NUM_PARALLEL_PROCESSORS 2
set_global_assignment -name SDC_FILE probe.sdc
set_global_assignment -name VERILOG_MACRO "SYNTHESIS=1"
set_instance_assignment -name GLOBAL_SIGNAL "GLOBAL CLOCK" -to clk
'''
    qsf += ''.join(f'set_instance_assignment -name VIRTUAL_PIN ON -to {p}\n' for p in scalar)
    qsf += ''.join(f'set_instance_assignment -name VIRTUAL_PIN ON -to {p}\n' for p in vectors)
    qsf += ''.join(f'set_global_assignment -name SYSTEMVERILOG_FILE {Path(p).name}\n' for p in SOURCES)
    (output/'probe.qsf').write_text(qsf)
    (output/'probe.sdc').write_text('create_clock -name cpu -period 125.000 [get_ports clk]\nderive_clock_uncertainty\n')
    # Exact constrained internal domains; virtual I/O remains intentionally
    # unqualified. STA exit alone never means positive slack.
    (output/'timing.tcl').write_text('''project_open probe
create_timing_netlist
read_sdc
update_timing_netlist
report_timing -setup -from_clock cpu -to_clock cpu -npaths 3 -detail summary -file internal-setup.txt
report_timing -hold -from_clock cpu -to_clock cpu -npaths 3 -detail summary -file internal-hold.txt
report_clock_fmax_summary -file fmax.txt
delete_timing_netlist
project_close
''')
    result = {'scope':'standalone BIU/queue only; no EU/VDU/SDRAM/board pins','device':args.device,'cpu_clock_mhz':8,
              'source_sha256':{p:sha(ROOT/p) for p in SOURCES},'steps':[], 'assembler':False,'programmer':False}
    for tool, extra in [('map',[]),('fit',[]),('sta',['-t','timing.tcl'])]:
        command = [str(QB/('quartus_'+tool+'.exe'))] + (extra if tool=='sta' else ['probe'])
        start = time.monotonic()
        with (output/(tool+'.log')).open('wb') as log:
            process = subprocess.run(command,cwd=output,stdout=log,stderr=subprocess.STDOUT,timeout=300)
        result['steps'].append({'command':command,'exit_code':process.returncode,'seconds':round(time.monotonic()-start,3),
                                'tool_sha256':sha(Path(command[0])),'log_sha256':sha(output/(tool+'.log'))})
        print(args.device,tool,process.returncode,flush=True)
        if process.returncode: break
    (output/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    return int(any(s['exit_code'] for s in result['steps']) or len(result['steps'])!=3)


if __name__=='__main__': raise SystemExit(main())
