# SPDX-License-Identifier: GPL-2.0-or-later
"""Standalone EU+BIU, common architectural/operand checks. No VDU/SDRAM."""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable as exe_name
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

from cpu_eu import conformance, directed
from cpu_eu_data import directed_data
from cpu_eu_alu import directed_alu
from cpu_eu_transfer import directed_transfer
from cpu_eu_stack import directed_stack
from cpu_eu_interrupt import directed_interrupt, acknowledge_probe
from cpu_eu_strings import directed_strings, sustained
from cpu_eu_stream import directed_stream
import compact_lockstep
import reference_lockstep

RTL=['rtl/cpu/palim8086_queue.sv','rtl/cpu/palim8086_biu.sv',
     'rtl/cpu/palim8086_eu.sv','rtl/cpu/palim8086_minimal.sv']
SOURCES=RTL+['sim/cpu_eu_bridge.cpp','tools/cpu_eu.py','tools/cpu_eu_data.py','tools/cpu_eu_alu.py','tools/cpu_eu_transfer.py','tools/cpu_eu_stack.py','tools/run_cpu_eu.py','tools/cpu_common.py',
             'tools/cpu_eu_interrupt.py','tools/cpu_eu_strings.py','tools/cpu_eu_stream.py','tools/cpu_eu_timing.py','tools/cpu_transport.py','verification/8086/sources.json']
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def run(command,output,name):
    start=time.monotonic()
    with (output/(name+'.log')).open('wb') as log:
        process=subprocess.run(list(map(str,command)),cwd=output,env=ENV,stdout=log,stderr=subprocess.STDOUT,timeout=180)
    print(name,process.returncode,flush=True)
    return {'command':list(map(str,command)),'exit_code':process.returncode,'seconds':round(time.monotonic()-start,3),
            'log_sha256':sha(output/(name+'.log'))}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True,type=Path);p.add_argument('--corpus',required=True,type=Path)
    p.add_argument('--latencies',default='0,1,7');p.add_argument('--limit',type=int)
    p.add_argument('--opcodes',default='00,A1',help='comma-separated pinned corpus opcodes')
    p.add_argument('--negative',choices=['drop-carry','ignore-segment','word-carry','reverse-direction','compare-writes','inc-carry','exchange-writeback','lea-reads','push-sp-old','invert-jcc','int-stack-order','rep-ignore-zf','one-inta','rep-prefix-leak'])
    p.add_argument('--execution-unit',choices=compact_lockstep.MODES+('lockstep-control',),default='standard',
                   help='compact: COMPACT_EXECUTION_UNIT=1; lockstep: both units, compared on every clock; lockstep-control: a wrong compact unit must stop the lockstep')
    p.add_argument('--reference',type=Path,help='folder with the RTL of a reference revision: this tree (standard or compact unit) is compared with it on every clock; with --negative the run passes only if the comparison stops it')
    p.add_argument('--reference-control',action='store_true',help='with --reference: a unit that waits one clock too long must stop the comparison')
    a=p.parse_args();out=a.output.resolve();latencies=[int(x) for x in a.latencies.split(',')]
    if a.negative and a.execution_unit!='standard':p.error('the mutations are of palim8086_eu.sv; use the standard execution unit')
    if a.reference and a.execution_unit not in ('standard','compact'):p.error('--reference compares the standard or the compact unit')
    if a.reference_control and (not a.reference or a.negative):p.error('--reference-control needs --reference and no --negative')
    opcodes=a.opcodes.upper().split(',')
    from cpu_common import SOURCES as PINS
    if not opcodes or len(set(opcodes))!=len(opcodes) or any(op+'.json.gz' not in PINS['sst8086']['sha256'] for op in opcodes):p.error('unknown/duplicate opcode')
    if out.exists() or not out.is_relative_to((ROOT/'build').resolve()):p.error('output must be NEW under build/')
    if any(x not in (0,1,7) for x in latencies) or (a.limit is not None and not 1<=a.limit<=2000):p.error('bad latency or limit')
    out.mkdir(parents=True)
    result={'kind':'original minimal CPU EU+BIU conformance','source_sha256':{n:sha(ROOT/n) for n in SOURCES},
            'negative':a.negative,'steps':[],'queue_mode':'cold','physical_timing_claim':False,'VDU_SDRAM_included':False}
    if a.execution_unit!='standard':
        result['execution_unit']=a.execution_unit;result['source_sha256'][compact_lockstep.COMPACT]=sha(ROOT/compact_lockstep.COMPACT)
    for name in SOURCES:
        snapshot=out/'source-snapshot'/name;snapshot.parent.mkdir(parents=True,exist_ok=True)
        snapshot.write_bytes((ROOT/name).read_bytes())
    try:
        rtl=[ROOT/n for n in RTL]
        if a.negative:
            source=(ROOT/RTL[2]).read_text()
            old,new={
                'drop-carry':('arithmetic_flags[0]=preserve_carry ? flags[0] : (logical_operation ? 1\'b0 : (alu_word ? sum[16] : sum[8]));',"arithmetic_flags[0]=1'b0;"),
                'word-carry':('alu_word ? sum[16] : sum[8]',"alu_word ? 1'b0 : sum[8]"),
                'ignore-segment':('wire apply_segment_override=override_valid && !(retired && run);',"wire apply_segment_override=1'b0;"),
                'reverse-direction':('((opcode[1] || effective_address_only || extension_mode==EXT_POINTER) ? queue_byte[5:3] : queue_byte[2:0]);',
                                      '((opcode[1] || effective_address_only || extension_mode==EXT_POINTER) ? queue_byte[2:0] : queue_byte[5:3]);'),
                'compare-writes':('if(suppress_write) begin',"if(1'b0 && suppress_write) begin"),
                'inc-carry':('preserve_carry ? flags[0] :',"1'b0 ? flags[0] :"),
                'exchange-writeback':('if(alu_word) gpr[exchange_register]<=destination_value;',
                                      'if(alu_word) gpr[exchange_register]<=source_value;'),
                'lea-reads':('else if(effective_address_only) begin source_value<=operand_offset;state<=MOV_EXEC;end',
                             'else if(effective_address_only) begin source_value<=operand_offset;state<=READ_REQ;end'),
                'push-sp-old':("stack_value<=decode_byte[2:0]==4 ? gpr[4]-16'd2 : gpr_read_a;",'stack_value<=gpr_read_a;'),
                'invert-jcc':('condition=result^code[0];','condition=!(result^code[0]);'),
                'int-stack-order':("stack_step==0 ? segment[1] : stack_return_ip", "stack_step==0 ? stack_return_ip : segment[1]"),
                'rep-ignore-zf':("(!string_compare || (repeat_mode==2 ? flags[6] : !flags[6]))", "1'b1"),
                'rep-prefix-leak':("wire [1:0] decode_repeat_mode=(retired && run) ? 2'd0 : repeat_mode;",'wire [1:0] decode_repeat_mode=repeat_mode;'),
                'one-inta':("else if(intr && flags[9] && !sti_shadow) begin interrupt_kind<=3;event_next<=INTA1_REQ;state<=EVENT_DRAIN;end",
                            "else if(intr && flags[9] && !sti_shadow) begin interrupt_kind<=3;event_next<=INTA2_REQ;state<=EVENT_DRAIN;end")
            }[a.negative]
            assert source.count(old)==1
            mutated=out/'palim8086_eu.sv';mutated.write_text(source.replace(old,new));rtl[2]=mutated
        if a.execution_unit!='standard':rtl.append(ROOT/compact_lockstep.COMPACT)
        if a.execution_unit=='lockstep-control':
            wrong=out/'palim8086_eu_compact.sv';wrong.write_text(compact_lockstep.control(rtl[-1].read_text()));rtl[-1]=wrong
        if a.reference:
            if a.reference_control:
                unit=-1 if a.execution_unit=='compact' else 2
                wrong=out/rtl[unit].name;wrong.write_text(reference_lockstep.control(rtl[unit].read_text()));rtl[unit]=wrong
            extra,top=reference_lockstep.arguments(a.execution_unit,'palim8086_minimal',out,rtl,a.reference.resolve())
            result['reference']={'compared':'every output of palim8086_minimal with the reference, on every clock','control':a.reference_control,
                                 'rtl_sha256':{path.name:sha(path) for path in extra[3:]}}
        else:extra,top=compact_lockstep.arguments(a.execution_unit.split('-')[0],'palim8086_minimal',out,rtl)
        result['compiled_rtl_sha256']={path.name:sha(path) for path in rtl}
        result['steps'].append(run([VL/('bin/verilator_bin.exe' if __import__('os').name=='nt' else 'bin/verilator'),'--cc','--exe','--assert','-Wall','-Wno-fatal',
            '--top-module',top,'--Mdir','obj_dir',
            '-CFLAGS',CXXFLAGS,*extra,*rtl,ROOT/'sim/cpu_eu_bridge.cpp'],out,'verilate'))
        if result['steps'][-1]['exit_code']:raise RuntimeError('EU verilate failed')
        result['steps'].append(run([MAKE,'-C','obj_dir','-f','Vpalim8086_minimal.mk','-j4'],out,'compile'))
        if result['steps'][-1]['exit_code']:raise RuntimeError('EU compile failed')
        executable=out/exe_name('obj_dir/Vpalim8086_minimal');result['executable_sha256']=sha(executable)
        if a.execution_unit=='lockstep-control':
            # The wrong unit differs on the first wait, so the first directed test must end the simulation.
            try:directed(executable,out/'traces');stopped=False
            except Exception as error:stopped=True;result['expected_rejection_errors']=[repr(error)[:400]]
            result['passed']=stopped;return 0 if stopped else 1
        if a.reference and (a.negative or a.reference_control):
            # A wrong unit: the tests may fail or not, the comparison with the reference has to stop the simulation.
            try:
                directed(executable,out/'traces');directed_data(executable,out/'traces');directed_alu(executable,out/'traces');directed_transfer(executable,out/'traces');directed_stack(executable,out/'traces')
                directed_interrupt(executable,out/'traces');directed_strings(executable,out/'traces');directed_stream(executable,out/'traces')
                for latency in latencies:conformance(executable,a.corpus,latency,a.limit,opcodes)
            except Exception as error:result['expected_rejection_errors']=[repr(error)[:400]]
            result['reference']['difference_seen']=reference_lockstep.difference_seen(out)
            result['passed']=result['reference']['difference_seen'];return 0 if result['passed'] else 1
        if not a.negative:
            result['directed']=directed(executable,out/'traces')+directed_data(executable,out/'traces')+directed_alu(executable,out/'traces')+directed_transfer(executable,out/'traces')+directed_stack(executable,out/'traces')+directed_interrupt(executable,out/'traces')+directed_strings(executable,out/'traces')+directed_stream(executable,out/'traces')+[sustained(executable,n,out/'traces',streaming) for n in (0,1,7) for streaming in (False,True)]
        result['conformance']=[]
        for latency in ([] if a.negative in ('one-inta','rep-prefix-leak') else latencies):
            comparison,observations=conformance(executable,a.corpus,latency,a.limit,opcodes)
            result['conformance'].append(comparison)
            (out/f'observations-{latency}.jsonl').write_text(''.join(json.dumps(o)+'\n' for o in observations),encoding='utf-8')
            print(json.dumps({k:v for k,v in comparison.items() if k!='failures'}),flush=True)
            if comparison['failures']:break
        failures=[f for c in result['conformance'] for f in c['failures']]
        if a.negative=='rep-prefix-leak':
            result['passed']=False
            try:directed_stream(executable,out/'traces')
            except AssertionError as error:
                result['expected_rejection_errors']=[str(error)]
                result['passed']='adjacent-string-source-advance' in str(error)
        elif a.negative=='one-inta':
            count=acknowledge_probe(executable)
            result['actual_acknowledges']=count;result['expected_rejection_errors']=[f'INTA-count:{count}!=2']
            result['passed']=count==1
        elif a.negative:
            expected='flags' if a.negative in ('drop-carry','word-carry','inc-carry') else None
            errors=[error for f in failures for layer in f['comparison']['layers'].values() for error in layer.get('errors',[])]
            result['passed']=bool(failures) and (expected is None or any('register:'+expected==error for error in errors))
            result['expected_rejection_errors']=errors
        else:result['passed']=not failures
        if a.reference:
            result['reference']['difference_seen']=reference_lockstep.difference_seen(out)
            result['passed']=result['passed'] and not result['reference']['difference_seen']
    except Exception as error:
        result['passed']=False;result['error']=repr(error);raise
    finally:(out/'result.json').write_bytes((json.dumps(result,indent=2)+'\n').encode())
    print(json.dumps({'passed':result['passed'],'negative':a.negative,'directed':len(result.get('directed',[]))}))
    return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
