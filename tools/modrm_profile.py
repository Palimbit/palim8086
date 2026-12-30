# SPDX-License-Identifier: GPL-3.0-or-later
"""Reverse only the explicitly inventoried selector rewrite for scoped audits."""
import hashlib
import json
from toolchain import ROOT


def before_modrm(source):
    record = json.loads((ROOT / 'verification/modrm-promotion-20261112.json').read_text(encoding='utf-8'))
    data = source.replace('\r\n', '\n').encode('utf-8')
    assert hashlib.sha256(data).hexdigest() == record['promoted_EU_LF_sha256']
    lines = data.decode('utf-8').splitlines(True)
    edits = []
    delta = 0
    for edit in record['EU_edits']:
        edits.append((edit['start'] + delta, edit))
        delta += len(edit['new']) - len(edit['old'])
    for start, edit in reversed(edits):
        assert lines[start:start + len(edit['new'])] == edit['new'], 'Unexpected selector rewrite'
        lines[start:start + len(edit['new'])] = edit['old']
    restored = ''.join(lines)
    assert hashlib.sha256(restored.encode('utf-8')).hexdigest() == record['previous_EU_LF_sha256']
    return restored
