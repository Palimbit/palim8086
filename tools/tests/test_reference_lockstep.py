# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
import sys,tempfile,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import compact_eu,compact_lockstep,reference_lockstep

RTL=compact_lockstep.ROOT/'rtl/cpu'

class ReferenceLockstepTests(unittest.TestCase):
    def test_wrapper_has_every_port_of_each_top_and_compares_all_outputs(self):
        for top in ('palim8086_minimal','palim8086_maximum','palim8086_isolated'):
            source=(RTL/(top+'.sv')).read_text(encoding='utf-8');ports=compact_lockstep.ports(source,top)
            for compact in (False,True):
                text=reference_lockstep.wrapper(source,top,compact,'marker.txt')
                self.assertIn(f'{top} #(.COMPACT_EXECUTION_UNIT({int(compact)})) candidate',text)
                self.assertIn(f'{top}_reference reference',text)
                for direction,_,name in ports:
                    self.assertIn(f'.{name}({name})',text)
                    if direction=='output':self.assertIn(f'.{name}(reference_{name})',text)
                self.assertEqual(text.split('module palim8086_lockstep')[1].count('reference_'),3*sum(d=='output' for d,_,_ in ports))
                self.assertIn('$fopen("marker.txt","w")',text)
    def test_reference_modules_are_renamed_and_only_they(self):
        with tempfile.TemporaryDirectory() as folder:
            written=reference_lockstep.reference_sources(RTL,folder)
            self.assertEqual(sorted(p.name for p in written),sorted(p.stem+'_reference.sv' for p in RTL.glob('*.sv')))
            for path in written:
                text=path.read_text(encoding='utf-8');original=(RTL/(path.stem[:-len('_reference')]+'.sv')).read_text(encoding='utf-8')
                self.assertEqual(text.replace('_reference',''),original)
                self.assertFalse(reference_lockstep.MODULES.search(text.replace('_reference','')) and
                                 [name for name in reference_lockstep.MODULES.findall(text) if not name.endswith('_reference')])
            with self.assertRaises(ValueError):reference_lockstep.reference_sources(Path(folder)/'missing',folder)
    def test_the_top_is_found_in_a_mutated_copy_with_another_name(self):
        with tempfile.TemporaryDirectory() as folder:
            mutated=Path(folder)/'mutated.sv';mutated.write_text((RTL/'palim8086_maximum.sv').read_text(encoding='utf-8'),encoding='utf-8')
            sources=[path for path in RTL.glob('*.sv') if path.stem!='palim8086_maximum']+[mutated]
            extra,top=reference_lockstep.arguments('standard','palim8086_maximum',folder,sources,RTL)
            self.assertEqual(top,'palim8086_lockstep');self.assertEqual(extra[:2],['--prefix','Vpalim8086_maximum'])
            self.assertIn('palim8086_maximum_reference reference',Path(extra[2]).read_text(encoding='utf-8'))
    def test_control_changes_only_the_wait_counter_load(self):
        for unit in (compact_eu.SOURCE,compact_eu.TARGET):
            text=unit.read_text(encoding='utf-8');wrong=reference_lockstep.control(text)
            self.assertNotEqual(wrong,text);self.assertIn(len(text)-len(wrong),(len("-6'd1"),len("-10'd1")))
        with self.assertRaises(ValueError):reference_lockstep.control('module empty;endmodule')
    def test_a_difference_is_one_file_in_the_build_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(reference_lockstep.difference_seen(folder))
            (Path(folder)/reference_lockstep.MARKER).write_text('outputs differ at time 0\n',encoding='utf-8')
            self.assertTrue(reference_lockstep.difference_seen(folder))

    def test_the_build_folder_is_named_only_for_a_reference_build(self):
        with tempfile.TemporaryDirectory() as folder:
            executable=Path(folder)/'obj_dir/Vtop';self.assertIsNone(reference_lockstep.build_folder(executable))
            reference_lockstep.arguments('standard','palim8086_isolated',folder,sorted(RTL.glob('*.sv')),RTL)
            self.assertEqual(reference_lockstep.build_folder(executable),Path(folder).resolve())

if __name__=='__main__':unittest.main()
