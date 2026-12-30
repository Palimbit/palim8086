# SPDX-License-Identifier: GPL-3.0-or-later
"""Follow the reviewed-hash chain across the 2026-11-19 identifier rename.

Earlier intake and maintenance records keep their original paths and hashes.
This module maps such an entry to the current file and proves that every
mechanically renamed file differs from its predecessor only by the recorded
identifier substitutions. No hardware access.
"""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
RECORD=ROOT/'verification/rename-20261119.json'
# Additive maintenance manifests that apply after the rename, oldest first.
LATER=['verification/maintenance-20261119.json','verification/maintenance-20261121.json','verification/maintenance-20261126.json','verification/maintenance-20261217.json','verification/maintenance-20261219.json','verification/maintenance-20261224.json','verification/maintenance-20261230.json']
def later(path,expected):
    """Continue a current path/hash through the later maintenance manifests."""
    for name in LATER:
        change=json.loads((ROOT/name).read_text(encoding='utf-8'))['changes'].get(path)
        if change:
            if change['before_sha256']!=expected:raise ValueError('Maintenance does not continue reviewed hash: '+path)
            expected=change['after_sha256']
    return expected
def removed():
    """Files a later manifest records as deliberately removed, with their last hash."""
    result={}
    for name in LATER:result.update(json.loads((ROOT/name).read_text(encoding='utf-8')).get('removed',{}))
    return result
def digest(data):return hashlib.sha256(data).hexdigest()
def load():return json.loads(RECORD.read_text(encoding='utf-8'))
def follow(path,expected,record=None):
    """Return the current (path, sha256) for an earlier reviewed path/hash."""
    record=record or load()
    for current,item in record['files'].items():
        if item['previous_path']!=path:continue
        if expected not in (item['before_sha256'],item.get('manifest_sha256')):
            raise ValueError('Rename record does not continue reviewed hash: '+path)
        return current,later(current,item['after_sha256'])
    return path,later(path,expected)
def restore(data,record):
    """Undo the recorded substitutions, yielding the pre-rename bytes."""
    for old,new in reversed(record['substitutions']):data=data.replace(new.encode(),old.encode())
    return data
def verify(record=None):
    record=record or load();mechanical=0
    for current,item in record['files'].items():
        p=Path(current)
        if p.is_absolute() or '..' in p.parts:raise ValueError('Non-relative rename path')
        data=(ROOT/p).read_bytes()
        final=later(current,item['after_sha256'])
        if digest(data)!=final:raise ValueError('Renamed source changed: '+current)
        if final!=item['after_sha256']:continue
        if item['previous_path']!=current and (ROOT/item['previous_path']).exists():
            raise ValueError('Superseded path still present: '+item['previous_path'])
        if item['kind']=='identifier-substitution':
            if digest(restore(data,record))!=item['before_sha256']:
                raise ValueError('Not a pure identifier substitution: '+current)
            mechanical+=1
    gone=removed();edited=0
    for name,expected in record['historical_records_sha256'].items():
        if name in gone:
            if gone[name]['sha256']!=expected or (ROOT/name).exists():raise ValueError('Removal not as recorded: '+name)
            continue
        # A later manifest may correct a historical document; it must start
        # from the recorded hash.
        final=later(name,expected);edited+=final!=expected
        if digest((ROOT/name).read_bytes())!=final:raise ValueError('Historical record changed: '+name)
    return {'files':len(record['files']),'identifier_substitution_proven':mechanical,
            'historical_records_unchanged':len(record['historical_records_sha256'])-len(gone)-edited,
            'historical_records_edited_by_later_manifest':edited,
            'historical_records_removed':len(gone)}
if __name__=='__main__':print(json.dumps(dict(verify(),passed=True)))
