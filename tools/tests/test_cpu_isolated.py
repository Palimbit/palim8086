# SPDX-License-Identifier: GPL-2.0-or-later
from copy import deepcopy
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cpu_isolated import program,minimize_failure,check_program,encode
from cpu_coverage import classify,MODRM,PREFIXES,probe

class IsolatedProgramTests(unittest.TestCase):
    def test_seed_reproduces_all_inputs_and_local_block_reduction_remains_decodable(self):
        first=program(8086,64)
        self.assertEqual(first,program(8086,64))
        self.assertNotEqual(first['code'],program(8087,64)['code'])
        reduced=program(8086,blocks=first['blocks'][::2])
        self.assertEqual(reduced['code'][-1],0xf4)
        self.assertEqual(reduced['metadata'][len(reduced['code'])-1]['opcode'],0xf4)
    def test_reducer_requires_reproduced_failure_and_respects_budget(self):
        blocks=[[1],[2],[3],[4],[5]]
        result=minimize_failure(blocks,lambda candidate:[3] in candidate,budget=16)
        self.assertEqual(result['blocks'],[[3]])
        self.assertLessEqual(result['attempts'],16)
        self.assertFalse(result['minimality_claimed'])
        self.assertEqual(minimize_failure(blocks,lambda candidate:False,budget=1)['blocks'],blocks)
    def test_defined_register_flag_and_operand_mutations_are_not_hidden(self):
        expected={'states':[[0]*14],'flags_masks':[0xffef],'ram':[[1,2]],'operand_bytes':[['W',1,2]]}
        good={'passed':True,'retire':deepcopy(expected['states']),'ram':[[1,2]],'operand_bytes':[['W',1,2]]}
        self.assertEqual(check_program({},expected,good),[])
        good['retire'][0][13]=0x10
        self.assertEqual(check_program({},expected,good),[])
        for field in ('register','flags','ram','operands','retire'):
            changed=deepcopy(good)
            if field=='register':changed['retire'][0][0]=1
            elif field=='flags':changed['retire'][0][13]|=1
            elif field=='ram':changed['ram'][0][1]=3
            elif field=='operands':changed['operand_bytes']*=2
            else:changed['retire']*=2
            self.assertTrue(check_program({},expected,changed),field)
    def test_subject_encoding_never_includes_expected_or_reference_values(self):
        case=program(1,1);case.update(query=[0x20000],expected={'secret':999999999999},reference='forbidden')
        text=encode(case)
        self.assertNotIn('999999999999',text)
        self.assertNotIn('forbidden',text)
    def test_generated_program_never_consumes_undefined_flags(self):
        for seed in range(16):
            case=program(seed,512);mask=65535
            for offset,info in sorted(case['metadata'].items()):
                self.assertFalse(info['reads_flags']&~mask,(seed,offset))
                mask=(mask|info['defined'])&~info['undefined']

class DecodeCoverageTests(unittest.TestCase):
    def test_all_primary_bytes_and_modrm_forms_have_a_declared_class(self):
        counts={}
        for op in range(256):
            for mr in (range(256) if op in MODRM else [None]):
                name=classify(op,mr);counts[name]=counts.get(name,0)+1
        self.assertEqual(sum(counts.values()),17596)
        self.assertEqual(counts['unsupported-local'],400)
        self.assertEqual(counts['accepted-unqualified-encoding'],672)
        self.assertEqual(counts['prefix'],8)
    def test_structural_invalids_do_not_become_undocumented_hardware_truth(self):
        for op,mr in ((0x8d,0xc0),(0xc4,0xff),(0xc5,0xc0),(0xff,0xd8),(0xfe,0x10)):
            self.assertEqual(classify(op,mr),'unsupported-local')
        for op,mr in ((0xc6,0x08),(0xc7,0xf8),(0x8f,0xff)):
            self.assertEqual(classify(op,mr),'accepted-unqualified-encoding')
        self.assertEqual(classify(0x8e,0xc8),'selected-alias')
    def test_prefix_and_modrm_input_errors_rejected(self):
        for op,mr in ((True,None),(-1,None),(256,None),(0x90,0),(0x8b,None),(0x26,1),(0x8b,256)):
            with self.subTest(op=op,mr=mr),self.assertRaises(ValueError):classify(op,mr)
    def test_probe_contains_real_opcode_and_safe_initial_data_only(self):
        case=probe(0x8b,0x86)
        data=dict(case['ram']);self.assertEqual([data[0x10000+i] for i in range(4)],[0x8b,0x86,1,1])
        self.assertEqual(case['count'],1)
        self.assertNotIn('expected',case)
if __name__=='__main__':unittest.main()
