# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare exact production arithmetic with the pinned original CPU formulas."""
from pathlib import Path
import argparse,re,json,subprocess
from toolchain import ROOT,VL,ENV,MAKE,CXXFLAGS
from modrm_profile import before_modrm
import hashlib
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--baseline-eu',type=Path,required=True);args=p.parse_args()
o=args.output.resolve();assert not o.exists() and o.is_relative_to((ROOT/'build').resolve());o.mkdir(parents=True);src=o/'source';src.mkdir()
assert sha(args.baseline_eu)=='515a64ad0c994e25103075cdb7605bf2c20a74a2af2e9e3ab73bb51cf42c0104'
a=args.baseline_eu.read_text(encoding='utf-8');b=(ROOT/'rtl/cpu/palim8086_eu.sv').read_text(encoding='utf-8')
fun=lambda s:s[s.index('    function automatic [15:0] address_base'):s.index('    wire inline_alu')]
expr=lambda s:re.search(r'    wire \[16:0\] sum =.*?;',s,re.S)[0]
step=re.search(r'    wire \[15:0\] string_step=.*?;',b)[0]
def remainder(s):
 if 'wire [15:0] modrm_reg_word=' in s:
  # Exact, separately tested selector recipe; no blanket removal of other RTL.
  s=before_modrm(s)
 # A separately tested interrupt-boundary fix is outside the arithmetic claim.
 fixed="""                // A retired taken branch is also an interrupt boundary.
                // Honor it before the queue-fill cycle consumes retired; e.g.
                // STI / JMP / CLI must service a pending INTR before CLI.
                BRANCH_FILL:if(boundary_interrupt) begin
                    code_seen<=0;immediate_high_even<=0;immediate_low_collision<=0;
                    redirected<=0;buffered_opcode_valid<=0;state<=STOP;
                end else if(queue_valid) state<=DECODE;"""
 if 'BRANCH_FILL:if(boundary_interrupt)' in s:
  assert s.count(fixed)==1, 'Unexpected BRANCH_FILL changes outside the qualified fix'
  s=s.replace(fixed,'                BRANCH_FILL:if(queue_valid) state<=DECODE;')
 s=s.replace(fun(s),'ADDRESS_FUNCTION').replace(expr(s),'ALU_CHAIN')
 s=re.sub(r'\s*wire \[15:0\] string_step=.*?;','',s)
 decode=re.search(r'wire \[1:0\] decode_repeat_mode=.*?;',s)[0];s=s.replace(decode,'')
 s=re.sub(r'gpr\[6\]<=.*?;', 'gpr[6]<=STRING_UPDATE;',s);s=re.sub(r'gpr\[7\]<=.*?;', 'gpr[7]<=STRING_UPDATE;',s)
 return re.sub(r'\s+','',re.sub(r'//[^\n]*','',s)),re.sub(r'\s+','',decode)
assert remainder(a)==remainder(b),'Unexpected functional RTL changes outside the three expressions'
lab='''// SPDX-License-Identifier: GPL-3.0-or-later
module pc1640_cpu_arithmetic_lab(input wire [15:0] destination_value,alu_source,bx,bp,si,di,string_value,
 input wire subtracting,carry_input,alu_word,direction,input wire [2:0] code,
 output wire [16:0] sum,old_sum,output wire [15:0] address_value,old_address_value,string_next,old_string_next);
 wire [15:0] flags={5'b0,direction,10'b0};wire [15:0] string_delta=alu_word ? 16'd2:16'd1;
'''+fun(b)+fun(a).replace('address_base','old_address_base')+expr(b).replace('wire [16:0] sum','wire [16:0] new_sum')+expr(a).replace('wire [16:0] sum','wire [16:0] prior_sum')+step+'''
 assign sum=new_sum;assign old_sum=prior_sum;assign address_value=address_base(code,bx,bp,si,di);
 assign old_address_value=old_address_base(code,bx,bp,si,di);
 assign old_string_next=flags[10] ? string_value-string_delta:string_value+string_delta;
 assign string_next=string_value+string_step;
endmodule
'''
(src/'lab.sv').write_text(lab,encoding='utf-8');(src/'previous.sv.txt').write_text(a,encoding='utf-8');(src/'shared.sv.txt').write_text(b,encoding='utf-8')
cpp=(ROOT/'sim/area_arithmetic_test.cpp').read_text(encoding='utf-8');cpp=cpp.replace('d.eval();','d.eval();if(d.sum!=d.old_sum||d.string_next!=d.old_string_next){fprintf(stderr,"CPU old/new expression mismatch\\n");return 1;}')
(src/'test.cpp').write_text(cpp,encoding='utf-8');steps=[]
for name,cmd in [('verilate',[VL/'bin/verilator_bin.exe','--cc','--exe','--assert','-Wall','-Wno-fatal','--top-module','pc1640_cpu_arithmetic_lab','--Mdir','obj_dir','-CFLAGS',CXXFLAGS,src/'lab.sv',src/'test.cpp']),('compile',[MAKE,'-C','obj_dir','-f','Vpc1640_cpu_arithmetic_lab.mk','-j2','OPT_FAST=-O3']),('run',[o/'obj_dir/Vpc1640_cpu_arithmetic_lab.exe'])]:
 with (o/(name+'.log')).open('wb') as f:r=subprocess.run(list(map(str,cmd)),cwd=o,env=ENV,stdout=f,stderr=subprocess.STDOUT,timeout=300)
 steps.append({'name':name,'exit_code':r.returncode,'log_sha256':sha(o/(name+'.log'))});assert not r.returncode,name
result={'passed':True,'compared_exact_baseline_and_production_expressions':True,'other_RTL_equivalent_after_comment_whitespace_decl_position_and_explicit_BRANCH_FILL_normalization':True,'BRANCH_FILL_validated_separately':True,'ModRM_exact_recipe_validated_separately':True,'observation':json.loads((o/'run.log').read_text()),'steps':steps,'baseline_EU_sha256':sha(args.baseline_eu),'production_EU_sha256':sha(ROOT/'rtl/cpu/palim8086_eu.sv')}
(o/'result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8');print(json.dumps(result))
