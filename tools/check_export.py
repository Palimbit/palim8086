# SPDX-License-Identifier: GPL-3.0-or-later
"""Check source custody and exclude private payloads from the source export."""
import hashlib,json
from pathlib import Path
import rename_record
ROOT=Path(__file__).resolve().parents[1]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    origin=json.loads((ROOT/'verification/origin.json').read_text())
    maintenance=json.loads((ROOT/'verification/maintenance-20261112.json').read_text(encoding='utf-8'))['changes']
    renamed=rename_record.load();rename=rename_record.verify(renamed)
    for item in origin['files']:
        expected=item.get('sha256') if item['transformation']=='byte-identical' else item['export_sha256']
        change=maintenance.get(item['destination'])
        if change:
            if change['before_sha256']!=expected:raise ValueError('Historical intake chain changed: '+item['destination'])
            expected=change['after_sha256']
        current,expected=rename_record.follow(item['destination'],expected,renamed)
        if sha(ROOT/current)!=expected:raise ValueError('Export changed: '+current)
    for path in (ROOT/'rtl/cpu').glob('*.sv'):
        if path.read_text().splitlines()[0]!='// SPDX-License-Identifier: GPL-3.0-or-later':raise ValueError('Unexpected RTL licence')
    blocked={'.rom','.img','.bin','.exe','.com','.sys','.rbf','.sof','.pdf','.zip','.gz'}
    for path in ROOT.rglob('*'):
        if path.relative_to(ROOT).parts[0] in ('.git','.dide','build','private'):continue
        if path.is_file() and path.suffix.lower() in blocked:raise ValueError('Binary/private payload: '+str(path))
    print(json.dumps({'passed':True,'original_inputs_checked':len(origin['files']),'RTL_files':len(list((ROOT/'rtl/cpu').glob('*.sv'))),'identifier_rename':rename,'private_payloads':False}))
if __name__=='__main__':main()
