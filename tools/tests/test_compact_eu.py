# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
import re,sys,tempfile,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import compact_eu,compact_lockstep

class CompactExecutionUnitTests(unittest.TestCase):
    def test_committed_compact_unit_is_the_one_derived_from_the_standard_unit(self):
        self.assertEqual(compact_eu.TARGET.read_bytes(),compact_eu.derive(compact_eu.SOURCE.read_bytes()))
    def test_derivation_refuses_a_source_it_does_not_recognise(self):
        source=compact_eu.SOURCE.read_bytes()
        for old,new in ((b"WAIT_REFETCH=80;",b"WAIT_REFETCH=80, EXTRA=81;"),           # a new state
                        (b"gpr[exchange_register]<=destination_value;",b"gpr[exchange_register]<=destination_value;gpr[destination_register]<=0;"),  # a new register write
                        (b"wait_clocks(ADDRESS_READY,3);",b"wait_clocks(ADDRESS_READY,10'd70);"),  # a wait too long for six bits
                        (b"wait_clocks(ADDRESS_READY,3);",b"shift_left<=8'(10'd3);")):  # a 10-bit constant that is not a wait
            self.assertEqual(source.count(old),1)
            with self.assertRaises(ValueError):compact_eu.derive(source.replace(old,new))
    def test_lockstep_wrapper_has_every_port_of_each_top_and_compares_all_outputs(self):
        for top in ('palim8086_minimal','palim8086_maximum','palim8086_isolated'):
            source=(compact_lockstep.ROOT/'rtl/cpu'/(top+'.sv')).read_text(encoding='utf-8')
            ports=compact_lockstep.ports(source,top);text=compact_lockstep.wrapper(source,top)
            self.assertGreater(len(ports),20)
            for direction,_,name in ports:
                self.assertIn(f'.{name}({name})',text)
                if direction=='output':self.assertIn(f'.{name}(compact_{name})',text)
            self.assertEqual(text.split('module palim8086_lockstep')[1].count('compact_'),3*sum(d=='output' for d,_,_ in ports))
    def test_standard_unit_is_not_changed_by_the_rewrites_of_the_compact_unit(self):
        # The rewrites live in the tool: the standard unit keeps its own form.
        standard=compact_eu.SOURCE.read_text(encoding='ascii')
        for name in ('state_code','waiting','quotient_signed','remainder_signed','gpr_w1','bcd_result','division_difference',
                     'dividend_negated','destination_negated','relative_target'):
            self.assertNotRegex(standard,r'\b'+name+r'\b')
    def test_compact_unit_shares_the_negations_and_the_relative_adder(self):
        compact=compact_eu.TARGET.read_text(encoding='utf-8')
        for negation in ('-raw_dividend','-destination_value'):self.assertEqual(compact.count(negation),1)
        self.assertNotIn("'b0-gpr[0]",compact);self.assertNotIn("consume_ip+16'd1+{",compact)
        self.assertEqual(compact.count('target_ip<=relative_target;'),2)
        source=compact_eu.SOURCE.read_bytes();old=b"    reg [15:0] unary_flags;"
        self.assertEqual(source.count(old),1)
        with self.assertRaises(ValueError):  # a negation of the operand that the rewrite does not know
            compact_eu.derive(source.replace(old,b"    wire [15:0] another=-destination_value;\r\n"+old))
        old=b"target_ip<=consume_ip+16'd1+{queue_byte,low_byte};";self.assertEqual(source.count(old),1)
        with self.assertRaises(ValueError):  # a third relative target
            compact_eu.derive(source.replace(old,old+old))
    def test_compact_unit_negates_a_division_result_once(self):
        compact=compact_eu.TARGET.read_text(encoding='utf-8')
        self.assertEqual(compact.count('-division_quotient'),1);self.assertEqual(compact.count('-division_remainder'),1)
        source=compact_eu.SOURCE.read_bytes();old=b"gpr[2]<=remainder_negative ? -division_remainder[15:0] : division_remainder[15:0];"
        self.assertEqual(source.count(old),1)
        with self.assertRaises(ValueError):compact_eu.derive(source.replace(old,b"gpr[2]<=division_remainder[15:0];"))
    def test_compact_unit_keeps_the_state_that_follows_a_wait_in_the_state_register(self):
        compact=compact_eu.TARGET.read_text(encoding='utf-8')
        self.assertNotIn('timing_next<=',compact)
        self.assertNotRegex(compact,r'(?<!\w)state<=')
        self.assertIn('wire [80:0] state=waiting ? MICRO_WAIT : state_code;',compact)
        self.assertIn('wire [80:0] timing_next=state_code;',compact)
    def test_derivation_refuses_a_wait_entered_outside_wait_clocks(self):
        source=compact_eu.SOURCE.read_bytes();old=b"FAR_DRAIN:if(bus_idle) state<=BRANCH;"
        self.assertEqual(source.count(old),1)
        for new in (b"FAR_DRAIN:if(bus_idle) begin state<=MICRO_WAIT;timing_next<=BRANCH;end",
                    b"FAR_DRAIN:if(bus_idle) begin state<=BRANCH;state<=MICRO_WAIT;end"):
            with self.assertRaises(ValueError):compact_eu.derive(source.replace(old,new))
    def test_compact_unit_tests_a_state_by_its_bit(self):
        compact=compact_eu.TARGET.read_text(encoding='utf-8')
        self.assertNotRegex(compact,r'\b(?:state|timing_next)\s*[!=]=')
        self.assertNotIn('case(state)',compact)
        self.assertEqual(compact.count("unique case(1'b1)"),1)
        bits=dict(re.findall(r'\b(\w+)_BIT=(\d+)',compact))
        self.assertEqual(sorted(int(n) for n in bits.values()),list(range(compact_eu.STATES)))
        for name in re.findall(r'\b(?:state|timing_next)\[(\w+)_BIT\]',compact):self.assertIn(name,bits)
        # a state that is entered has its one-hot constant on its own bit
        for name,bit in re.findall(r"\b(\w+)=81'd1<<(\w+)_BIT",compact):self.assertEqual(name,bit)
    def test_derivation_refuses_a_state_compared_for_inequality(self):
        source=compact_eu.SOURCE.read_bytes();old=b"assign queue_first=(state==DECODE && "
        self.assertEqual(source.count(old),1)
        with self.assertRaises(ValueError):compact_eu.derive(source.replace(old,b"assign queue_first=(state!=STOP && state==DECODE && "))
    def test_a_byte_write_carries_its_value_in_the_low_byte_of_the_port(self):
        compact=compact_eu.TARGET.read_text(encoding='utf-8')
        calls=re.findall(r"write_gpr_(?:shared|second)\((.*),(2'b\d\d)\);",compact)
        self.assertEqual(len(calls),35)
        for arguments,enable in calls:
            self.assertNotRegex(arguments,r",8'b0\}$")  # nothing is placed in the high byte for a byte write
        self.assertEqual(sum(enable=="2'b10" for _,enable in calls),sum(enable=="2'b01" for _,enable in calls))
        for port in '12':self.assertIn(f"gpr[gpr_a{port}][15:8]<=gpr_b{port}[0] ? gpr_d{port}[15:8] : gpr_d{port}[7:0];",compact)
    def test_derivation_refuses_a_byte_result_it_does_not_know(self):
        source=compact_eu.SOURCE.read_bytes();old=b"[15:8]<=alu_result[7:0];"
        self.assertEqual(source.count(old),2)
        with self.assertRaises(ValueError):compact_eu.derive(source.replace(old,b"[15:8]<=target_ip[7:0];"))
    def test_the_top_is_found_in_a_mutated_copy_with_another_name(self):
        rtl=compact_lockstep.ROOT/'rtl/cpu'
        with tempfile.TemporaryDirectory() as folder:
            mutated=Path(folder)/'mutated.sv';mutated.write_text((rtl/'palim8086_maximum.sv').read_text(encoding='utf-8'),encoding='utf-8')
            sources=[path for path in rtl.glob('*.sv') if path.stem!='palim8086_maximum']+[mutated]
            extra,top=compact_lockstep.arguments('lockstep','palim8086_maximum',folder,sources)
            self.assertEqual(top,'palim8086_lockstep')
            self.assertIn('palim8086_maximum #(.COMPACT_EXECUTION_UNIT(1)) compact',Path(extra[2]).read_text(encoding='utf-8'))
    def test_lockstep_control_changes_only_the_wait_counter_load(self):
        compact=compact_eu.TARGET.read_text(encoding='utf-8');wrong=compact_lockstep.control(compact)
        self.assertNotEqual(wrong,compact);self.assertEqual(len(wrong)+len("-6'd1"),len(compact))

if __name__=='__main__':unittest.main()
