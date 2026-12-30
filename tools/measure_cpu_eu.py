# SPDX-License-Identifier: GPL-3.0-or-later
"""Minimum EU+BIU standalone virtual-pin probe; no VDU/SDRAM or programmer."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time

ROOT=Path(__file__).resolve().parents[1]
SOURCES=['rtl/cpu/palim8086_queue.sv','rtl/cpu/palim8086_biu.sv',
         'rtl/cpu/palim8086_eu.sv','rtl/cpu/palim8086_minimal.sv']
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--device',required=True,choices=['EP4CE22F17C8','EP4CE55F23C8']);p.add_argument('--output',required=True,type=Path)
    p.add_argument('--top',choices=['palim8086_minimal','palim8086_maximum'],default='palim8086_minimal')
    p.add_argument('--compact-execution-unit',action='store_true',help='build with COMPACT_EXECUTION_UNIT=1')
    a=p.parse_args();out=a.output.resolve()
    if out.exists() or not out.is_relative_to((ROOT/'build').resolve()):p.error('output must be NEW under build/')
    out.mkdir(parents=True)
    if a.top=='palim8086_maximum':SOURCES.extend(['rtl/cpu/palim8288.sv','rtl/cpu/palim8086_maximum.sv'])
    if a.compact_execution_unit:SOURCES.append('rtl/cpu/palim8086_eu_compact.sv')
    for path in SOURCES:shutil.copyfile(ROOT/path,out/Path(path).name)
    scalar=['launch_valid','test_busy','bus_hold','bus_lock','bus_atomic','queue_first','run','intr','nmi','halted','interrupt_taken','reset','prefetch_enable','start','state_load','load_ready','idle','retired','unsupported',
            'queue_valid','queue_take','redirect_active','bus_valid','bus_cancel','bus_complete']
    vectors=['launch_kind','bus_segment_status','interrupt_kind','initial_state','architectural_state','unsupported_opcode','eu_state','queue_byte','queue_count',
             'queue_contents','code_cs','consume_ip','fetch_ip','redirect_cs','redirect_ip',
             'bus_kind','phase','bus_address','bus_lanes','bus_data','bus_read_data']
    if a.top=='palim8086_maximum':
        scalar=['reset','prefetch_enable','start','state_load','run','intr','nmi','test_busy','load_ready','idle','retired','unsupported','halted','interrupt_taken',
                'ready','rq0_n','rq1_n','rq0_drive_low','rq1_drive_low','bus_owned','a_status_oe','bhe_status_out','bhe_status_oe','status_oe','lock_n','lock_oe','rd_n','ale','den','dt_r',
                'mrdc_n','mwtc_n','amwc_n','iorc_n','iowc_n','aiowc_n','inta_n','queue_valid','queue_take','queue_first','redirect_active']
        vectors=['initial_state','architectural_state','interrupt_kind','unsupported_opcode','eu_state','ad_in','ad_out','ad_oe','a_status_out','status','qs','phase','bus_kind','bus_address','bus_lanes','bus_data','queue_byte','queue_count','queue_contents']
    (out/'probe.qpf').write_text('PROJECT_REVISION = "probe"\n')
    qsf=f'''set_global_assignment -name FAMILY "Cyclone IV E"
set_global_assignment -name DEVICE {a.device}
set_global_assignment -name TOP_LEVEL_ENTITY {a.top}
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY reports
set_global_assignment -name NUM_PARALLEL_PROCESSORS 2
set_global_assignment -name SDC_FILE probe.sdc
set_global_assignment -name VERILOG_MACRO "SYNTHESIS=1"
set_instance_assignment -name GLOBAL_SIGNAL "GLOBAL CLOCK" -to clk
'''
    if a.compact_execution_unit:qsf+='set_parameter -name COMPACT_EXECUTION_UNIT 1\n'
    qsf+=''.join(f'set_instance_assignment -name VIRTUAL_PIN ON -to {port}\n' for port in scalar+vectors)
    qsf+=''.join(f'set_global_assignment -name SYSTEMVERILOG_FILE {Path(path).name}\n' for path in SOURCES)
    (out/'probe.qsf').write_text(qsf)
    (out/'probe.sdc').write_text('create_clock -name cpu -period 125.000 -waveform {0.000 41.667} [get_ports clk]\nderive_clock_uncertainty\n')
    (out/'timing.tcl').write_text('''project_open probe
create_timing_netlist
read_sdc
update_timing_netlist
report_timing -setup -from_clock cpu -to_clock cpu -npaths 3 -detail summary -file internal-setup.txt
report_timing -hold -from_clock cpu -to_clock cpu -npaths 3 -detail summary -file internal-hold.txt
report_clock_fmax_summary -file fmax.txt
delete_timing_netlist
project_close
''')
    result={'kind':'isolated EU+BIU probe, 8MHz, virtual ports','device':a.device,'top':a.top,'compact_execution_unit':a.compact_execution_unit,
            'source_sha256':{path:sha(ROOT/path) for path in SOURCES},'steps':[],
            'limits':['CPU prototype; 8087 arithmetic and non-system 8288 modes excluded',
                      'default internal timing only; external pads, READY CDC and board unqualified'],
            'assembler':False,'programmer':False,'VDU_SDRAM_included':False}
    for tool in ['map','fit','sta']:
        command=[str(QB/('quartus_'+tool+'.exe'))]+(['-t','timing.tcl'] if tool=='sta' else ['probe'])
        start=time.monotonic()
        with (out/(tool+'.log')).open('wb') as log:
            process=subprocess.run(command,cwd=out,stdout=log,stderr=subprocess.STDOUT,timeout=300)
        result['steps'].append({'command':command,'exit_code':process.returncode,'seconds':round(time.monotonic()-start,3),
                                'tool_sha256':sha(Path(command[0])),'log_sha256':sha(out/(tool+'.log'))})
        print(a.device,tool,process.returncode,flush=True)
        if process.returncode:break
    (out/'result.json').write_bytes((json.dumps(result,indent=2)+'\n').encode())
    return int(len(result['steps'])!=3 or any(s['exit_code'] for s in result['steps']))


if __name__=='__main__':raise SystemExit(main())
