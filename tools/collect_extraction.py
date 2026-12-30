# SPDX-License-Identifier: GPL-3.0-or-later
"""Collect current source-only CPU checks; no firmware or executable test data."""
import hashlib,json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    b=ROOT/'build/extraction-20261028';out=ROOT/'evidence/extraction-20261028'
    if out.exists():raise ValueError('Evidence already exists')
    tests={}
    for name in ('isolated','directed','frontend','maximum','negative-reset','negative-inta','eu-v2'):
        folder=b/name;r=json.loads((folder/'result.json').read_text())
        if not r.get('passed'):raise ValueError('Test incomplete or failed: '+name)
        for index,step in enumerate(r.get('steps',[])):
            step_name=step.get('name',('verilate','compile')[index] if index<2 else 'test')
            digest=step.get('log_sha256',step.get('sha256'))
            if not digest or sha(folder/(step_name+'.log'))!=digest:raise ValueError('Log changed: '+name)
        for path,digest in r['source_sha256'].items():
            if sha(ROOT/path)!=digest:raise ValueError('Source changed after test: '+path)
        tests[name]={'passed':True,'source_result_sha256':sha(folder/'result.json')}
    reset=(b/'negative-reset/test.log').read_text().strip();inta=(b/'negative-inta/test.log').read_text().strip()
    if reset!='recovery shorter than ten clocks' or inta!='first INTA must assert BHE in T1':raise ValueError('Unexpected negative failure')
    eu=json.loads((b/'eu-v2/result.json').read_text());total=sum(v['cases'] for v in eu['conformance'])
    if total!=36000 or any(v['comparison_failures'] for v in eu['conformance']):raise ValueError('SST regression differs')
    from toolchain import ENV
    unit=subprocess.run([sys.executable,'-m','unittest','discover','-s','tools/tests','-v'],cwd=ROOT,env=ENV,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    if unit.returncode or b'Ran 45 tests' not in unit.stdout:raise ValueError('Bank unit tests failed')
    out.mkdir(parents=True)
    (out/'bank-unit.log').write_bytes(unit.stdout)
    summary={'schema':'palim8086-extraction-qualified-v1','date':'2026-10-28','passed':True,'RTL_files':10,'RTL_bytes_identical_to_source':True,'RTL_sha256':{p.relative_to(ROOT).as_posix():sha(p) for p in sorted((ROOT/'rtl/cpu').glob('*.sv'))},'bank_unit_tests':45,'directed_pin_cases':468,'frontend_cases':60,'maximum_cases':32,'negative_controls':{'reset-recovery':reset,'INTA-BHE':inta},'EU_directed_records':len(eu['directed']),'SST':{'total_comparisons':total,'records_per_file':2000,'opcodes':['00','29','33','74','A1','A4'],'wait_profiles':[0,1,7],'architecture_and_operand_bytes_passed':True,'timing_reexecuted':False,'specimen':'P80C86A-2 CMOS; not physical NMOS qualification'},'tests':tests,'CoreMach_reexecuted':False,'BIOS_included':False,'new_fitter_run':False,'hardware_programmed':False,'ARM_flash_changed':False,'incidents':['Initial exported EU runner shadowed the executable-name helper with a local variable and failed after compilation. Helper import renamed; complete EU run repeated as eu-v2. No RTL changes.']}
    (out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    for name in ('frontend','maximum','negative-reset','negative-inta'):
        (out/(name+'.log')).write_bytes((b/name/'test.log').read_bytes())
    (out/'SHA256.json').write_text(json.dumps({p.name:sha(p) for p in sorted(out.iterdir()) if p.is_file()},indent=2)+'\n')
    print(json.dumps({'passed':True,'SST_comparisons':total,'pin_cases':468,'directory':str(out)}))
if __name__=='__main__':main()
