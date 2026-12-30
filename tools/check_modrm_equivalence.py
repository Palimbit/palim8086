# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare production CPUs at every EFI half-edge across all ModR/M selectors.

Adapted from the PC1512 study_modrm_register_mux.py laboratory; shared CPU
bank helpers retain their own GPL notices. No board READY policy is introduced.
"""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from toolchain import ROOT, VL, MAKE, CXXFLAGS, ENV, executable
from cpu_isolated import directed_cases, check_directed, encode, ram
from cpu_eu import initial

BASELINE_SHA256 = 'c8d0dab49e2a0c857e74a4d2e212c7a75309ac1c2bc7cdd825aabce5eeb854b4'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cases():
    regs = initial(ax=0xa011, cx=0xb122, dx=0xc233, bx=0xd344, sp=0xe455,
                   bp=0xf566, si=0x8677, di=0x9788, flags=0xf003)
    for opcode in (0x00, 0x01, 0x02, 0x03, 0x28, 0x29, 0x30, 0x31, 0x86, 0x87,
                   0x88, 0x89, 0x8a, 0x8b, 0xd0, 0xd1, 0xd2, 0xd3):
        for mode in range(4):
            for code in range(64):
                state = {**regs, 'cx': 0xb103} if opcode in (0xd2, 0xd3) else regs
                displacement = ([0x37] if mode == 1 else [0x57, 0x12]
                                if mode == 2 or (mode == 0 and code % 8 == 6) else [])
                program = [opcode, mode * 64 + code, *displacement, 0xf4]
                yield {'id': f'modrm-{opcode:02x}-{mode}-{code:02x}', 'regs': state,
                       'ram': ram(state, program), 'count': 1, 'delay': code % 3,
                       'async': code % 2}


def run(folder, name, command, timeout=600, stdin=None):
    with (folder / (name + '.log')).open('wb') as log:
        subprocess.run(list(map(str, command)), cwd=folder, env=ENV, stdin=stdin,
                       stdout=log, stderr=subprocess.STDOUT, timeout=timeout, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-eu', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--negative-control', action='store_true')
    args = parser.parse_args()
    out = args.output.resolve()
    assert out.is_relative_to((ROOT / 'build').resolve()) and not out.exists()
    assert sha(args.baseline_eu) == BASELINE_SHA256, 'Unexpected baseline EU'
    out.mkdir(parents=True)
    config = json.loads((ROOT / 'component.json').read_text(encoding='utf-8'))
    inputs = [ROOT / name for name in config['rtl']['all']]
    host = (ROOT / 'sim/cpu_isolated_test.cpp').read_text(encoding='utf-8')
    old = '#include <iostream>'
    assert host.count(old) == 1
    host = host.replace(old, old + '\n#include <fstream>\n'
                        'static std::ofstream trace("half-edge-trace.bin",std::ios::binary);')
    old = '        bool rise=!previous_clk && d.clk,fall=previous_clk && !d.clk;'
    assert host.count(old) == 1
    host = host.replace(old, '''        const uint32_t sample[]={d.clk,d.ready,d.reset,d.ale,d.den,d.dt_r,d.ad_out,d.ad_oe,
            d.a_status_out,d.a_status_oe,d.bhe_status_out,d.bhe_status_oe,d.status,d.status_oe,
            d.mrdc_n,d.mwtc_n,d.amwc_n,d.iorc_n,d.iowc_n,d.aiowc_n,d.inta_n,
            d.lock_n,d.rq0_drive_low,d.rq1_drive_low,d.bus_owned,d.phase,d.bus_kind,
            d.bus_address,d.bus_data,d.bus_lanes,d.qs,d.queue_valid,d.queue_take,d.queue_first,
            d.queue_byte,d.queue_count,uint32_t(d.queue_contents),uint32_t(d.queue_contents>>32),
            d.redirect_active,d.eu_state,d.retired,d.halted,d.unsupported,d.unsupported_opcode,
            d.interrupt_taken,d.interrupt_kind,d.architectural_state[0],d.architectural_state[1],
            d.architectural_state[2],d.architectural_state[3],d.architectural_state[4],
            d.architectural_state[5],d.architectural_state[6]};
        trace.write(reinterpret_cast<const char*>(sample),sizeof(sample));
''' + old)
    host_path = out / 'half_edge_host.cpp'
    host_path.write_text(host, encoding='utf-8')
    directed = directed_cases()
    vectors = [*directed, *cases()]
    vector_path = out / 'cases.txt'
    vector_path.write_text(''.join(encode(case) for case in vectors), encoding='ascii')
    results = {}
    modes = ['baseline', 'candidate'] + (['wrong-byte-half'] if args.negative_control else [])
    for mode in modes:
        folder = out / mode
        folder.mkdir()
        rtl = inputs.copy()
        if mode != 'candidate':
            eu = folder / 'palim8086_eu.sv'
            if mode == 'baseline':
                eu.write_bytes(args.baseline_eu.read_bytes())
            else:
                code = (ROOT / 'rtl/cpu/palim8086_eu.sv').read_text(encoding='utf-8')
                needle = 'queue_byte[5] ? modrm_reg_word[15:8] : modrm_reg_word[7:0]'
                assert code.count(needle) == 1
                eu.write_text(code.replace(needle, '!queue_byte[5] ? modrm_reg_word[15:8] : modrm_reg_word[7:0]'), encoding='utf-8')
            rtl = [eu if p.name == eu.name else p for p in inputs]
        run(folder, 'verilate', [VL / 'bin/verilator_bin.exe' if __import__('os').name == 'nt'
            else VL / 'bin/verilator', '--cc', '--exe', '--assert', '-Wno-fatal',
            '--top-module', 'palim8086_isolated', '--Mdir', 'obj_dir', '-CFLAGS',
            CXXFLAGS, *rtl, host_path])
        run(folder, 'compile', [MAKE, '-C', 'obj_dir', '-f', 'Vpalim8086_isolated.mk',
                                '-j2', 'OPT_FAST=-O3'])
        exe = folder / 'obj_dir' / executable('Vpalim8086_isolated')
        with vector_path.open('rb') as stream:
            run(folder, 'observations', [exe], stdin=stream)
        rows = [json.loads(line) for line in (folder / 'observations.log').read_text().splitlines()]
        assert [row['id'] for row in rows] == [case['id'] for case in vectors]
        if mode != 'wrong-byte-half':
            assert all(row['passed'] for row in rows)
            assert all(not check_directed(case, row) for case, row in zip(directed, rows))
        results[mode] = {'observations_sha256': sha(folder / 'observations.log'),
                         'trace_sha256': sha(folder / 'half-edge-trace.bin'),
                         'trace_bytes': (folder / 'half-edge-trace.bin').stat().st_size,
                         'protocol_failures': sum(not row['passed'] for row in rows),
                         'RTL_sha256': {p.name: sha(p) for p in rtl}, 'executable_sha256': sha(exe)}
        print(mode, 'completed', len(rows), 'programs', flush=True)
    for field in ('observations_sha256', 'trace_sha256', 'trace_bytes'):
        assert results['baseline'][field] == results['candidate'][field], field
    if args.negative_control:
        assert results['wrong-byte-half']['observations_sha256'] != results['candidate']['observations_sha256']
        assert results['wrong-byte-half']['trace_sha256'] != results['candidate']['trace_sha256']
    record = {'passed': True, 'ModRM_programs': 4608, 'directed_programs': len(directed),
              'EFI_half_edges_identical': True, 'negative_control_rejected': args.negative_control,
              'baseline_EU_sha256': BASELINE_SHA256, 'cases_sha256': sha(vector_path),
              'host_sha256': sha(host_path), 'results': results,
              'READY_board_policy_added': False, 'physical_tested': False}
    (out / 'result.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
