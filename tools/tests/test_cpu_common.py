# SPDX-License-Identifier: GPL-2.0-or-later
"""Hand-authored bus fixtures and fault injection, independent of CPU subjects."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cpu_common as bank
import cpu_coremach as cm


def cycle(phase, address=0x12340, bhe=0, data=0, kind="MEMR", qs="-", byte=0):
    return [int(phase == "T1"), address, "--", "R--" if phase in ("T2", "T3", "Tw") else "---",
            "---", bhe, data, kind if phase in ("T1", "T2") else "PASV", phase, qs, byte]


def transfer(address=0x12340, bhe=0, data=0x3412, kind="MEMR"):
    return [cycle("T1", address, bhe, kind=kind), cycle("T2", 0xdead, bhe),
            cycle("T3", 0xbeef, bhe, data), cycle("T4", 0, bhe)]


def fixture():
    # MOV AX,[1234h], then a byte RMW fixture to detect excess bus writes.
    # These expected values are hand-authored, not read back from a CPU.
    regs = dict.fromkeys(bank.REGISTERS, 0)
    regs.update(cs=0x1000, ip=0x20, flags=0xf002)
    raw = {"name": "hand-authored comparator fixture", "test_hash": "fixture-8086", "test_num": 0,
           "bytes": [0xa1, 0x34, 0x12], "initial": {"regs": regs, "ram": [[0x12340, 0x12], [0x12341, 0x34]], "queue": [0xa1, 0x34, 0x12, 0x90, 0x90, 0x90]},
           "final": {"regs": {"ax": 0x3412, "ip": 0x23}, "ram": []},
           "cycles": [cycle("Ti", qs="F", byte=0xa1)] + transfer()}
    return bank.normalize(raw, "A1", {"opcodes": {"A1": {"status": "normal"}}})


def matching(case):
    e = deepcopy(case["expected"])
    return {"schema": "pc1512-cpu-observation-v1", "id": case["id"],
            "test_hash": case["source"]["test_hash"], "status": "ok", "layers": list(bank.LAYERS),
            "qualification": {"queue_mode": "sst-prefilled", "boundary": "sst-F-to-next-F", "clock_domain": "cpu"},
            **{k: e[k] for k in ("regs", "ram", "operand_bytes", "bus_cycles", "queue_reads", "trace")}}


class BusDecodeTests(unittest.TestCase):
    def test_even_word(self):
        self.assertEqual(bank.operand_bytes(bank.decode_bus(transfer())), [["R", 0x12340, 0x12], ["R", 0x12341, 0x34]])

    def test_odd_word_two_cycles(self):
        c = transfer(0x12341, 0, 0x12ee) + transfer(0x12342, 1, 0xdd34)
        self.assertEqual(bank.operand_bytes(bank.decode_bus(c)), [["R", 0x12341, 0x12], ["R", 0x12342, 0x34]])

    def test_byte_lanes_mask_only_inactive_half(self):
        self.assertEqual(bank.operand_bytes(bank.decode_bus(transfer(1, 0, 0x56ff))), [["R", 1, 0x56]])
        self.assertEqual(bank.operand_bytes(bank.decode_bus(transfer(2, 1, 0xff78))), [["R", 2, 0x78]])

    def test_last_wait_sample_and_t1_latch(self):
        c = transfer()
        c[3:3] = [cycle("Tw", 0xabcde, data=0xffff), cycle("Tw", 0xabcde, data=0x7856)]
        t = bank.decode_bus(c)[0]
        self.assertEqual((t["address"], t["data"], t["sample"]), (0x12340, 0x7856, 4))
        self.assertEqual(bank.operand_bytes([t]), [["R", 0x12340, 0x56], ["R", 0x12341, 0x78]])

    def test_capture_stops_after_write_t3(self):
        t = bank.decode_bus(transfer(kind="MEMW")[:-1])
        self.assertIsNone(t[0]["t4"])
        self.assertEqual(bank.operand_bytes(t), [["W", 0x12340, 0x12], ["W", 0x12341, 0x34]])

    def test_incomplete_fetch_has_no_operand(self):
        t = bank.decode_bus([cycle("T1", kind="CODE")])
        self.assertIsNone(t[0]["data"])
        self.assertEqual(bank.operand_bytes(t), [])

    def test_no_ale_and_no_lane_rejected(self):
        c = transfer()
        c[0][0] = 0
        with self.assertRaises(ValueError):
            bank.decode_bus(c)
        with self.assertRaises(ValueError):
            bank.decode_bus(transfer(1, 1))

    def test_unfinished_cycle_cannot_be_silently_discarded(self):
        with self.assertRaises(ValueError):
            bank.decode_bus(transfer()[:2] + transfer())

    def test_io_address_wrap_and_high_lane(self):
        c = transfer(0xffff, 0, 0x1200, "IOR") + transfer(0x10000, 1, 0x34, "IOR")
        self.assertEqual(bank.operand_bytes(bank.decode_bus(c)), [["I", 0xffff, 0x12], ["I", 0, 0x34]])
        self.assertEqual(bank.trace_projection(c)[4]["address"], 0)

    def test_trace_masks_inactive_data_but_preserves_timing(self):
        c = transfer(1, 0, 0x12ff)
        other = transfer(1, 0, 0x12aa)
        other[1][1] ^= 123  # multiplexed address invalid outside T1
        self.assertEqual(bank.trace_projection(c), bank.trace_projection(other))
        other[2][6] ^= 0x100
        self.assertNotEqual(bank.trace_projection(c), bank.trace_projection(other))


class ComparatorTests(unittest.TestCase):
    def test_undefined_saved_divide_flags_only_mask_arithmetic_bits(self):
        raw = deepcopy(fixture()['original'])
        raw['initial']['regs'].update(ss=0x2000, sp=0x101, flags=0xf202)
        raw['final']['regs'].update(sp=0xfb, cs=0, ip=0x400)
        raw['final']['ram'] = [[0x200ff, 2], [0x20100, 0xf2]]
        raw['cycles'] = transfer(0x200ff, 0, 0x0200, 'MEMW') + transfer(0x20100, 1, 0xf2, 'MEMW')
        case = bank.normalize(raw, 'F7.6', {'opcodes': {'F7': {'reg': {'6': {'flags-mask': 0xf72a}}}}})
        observation = matching(case)
        observation['layers'] = ['architecture', 'operand_bytes']
        # Arithmetic FLAGS bits are undefined, both in FLAGS and its saved copy.
        observation['regs']['flags'] ^= 0x8d5
        observation['ram'] = [[a, v ^ (0xd5 if a == 0x200ff else 8 if a == 0x20100 else 0)] for a, v in observation['ram']]
        observation['operand_bytes'][0][2] ^= 0xd5
        observation['operand_bytes'][1][2] ^= 8
        self.assertTrue(all(v['status'] != 'fail' for v in bank.compare(case, observation)['layers'].values()))
        # IF, addresses and transaction kinds remain strict. A dropped IF in
        # the saved copy must fail both memory and the operand-byte layer.
        observation['ram'] = [[a, v ^ (2 if a == 0x20100 else 0)] for a, v in observation['ram']]
        observation['operand_bytes'][1][2] ^= 2
        result = bank.compare(case, observation)
        self.assertEqual(result['layers']['architecture']['status'], 'fail')
        self.assertEqual(result['layers']['operand_bytes']['status'], 'fail')

    def test_saved_undefined_flags_never_mask_bus_timing_or_control_bits(self):
        case = fixture()
        case['expected']['undefined_flag_spill_masks'] = {0x12340: 0x2a, 0x12341: 0xf7}
        transfer = case['expected']['bus_cycles'][0]
        transfer['kind'] = 'W'
        observation = matching(case)
        observation['layers'] = ['bus_cycles']
        observation['bus_cycles'][0]['data'] ^= 0x08d5
        self.assertEqual(bank.compare(case, observation)['layers']['bus_cycles']['status'], 'pass')
        observation['bus_cycles'][0]['sample'] += 1
        self.assertEqual(bank.compare(case, observation)['layers']['bus_cycles']['status'], 'fail')
        observation = matching(case)
        observation['layers'] = ['bus_cycles']
        observation['bus_cycles'][0]['data'] ^= 0x0200
        self.assertEqual(bank.compare(case, observation)['layers']['bus_cycles']['status'], 'fail')

    def setUp(self):
        self.case = fixture()
        self.observation = matching(self.case)

    def status(self, observation, layer):
        return bank.compare(self.case, observation)["layers"][layer]["status"]

    def test_positive_control_is_comparator_selftest_only(self):
        for layer in bank.LAYERS:
            self.assertEqual(self.status(self.observation, layer), "pass")

    def test_mutations_each_layer_rejects_real_fault(self):
        # Each corruption has a distinct consequence that a golden replay alone
        # would miss. Every expected rejection is counted by the test runner.
        mutations = [
            ("architecture", lambda o: o["regs"].__setitem__("ip", 0x22)),
            ("architecture", lambda o: o["regs"].__setitem__("ds", 1)),
            ("architecture", lambda o: o["regs"].__setitem__("flags", 0xf003)),
            ("architecture", lambda o: o["ram"][0].__setitem__(1, 0x99)),
            ("architecture", lambda o: o["regs"].pop("ss")),
            ("operand_bytes", lambda o: o["operand_bytes"].append(["W", 0x90000, 0])),
            ("operand_bytes", lambda o: o["operand_bytes"].reverse()),
            ("operand_bytes", lambda o: o["operand_bytes"][1].__setitem__(2, 0x99)),
            ("bus_cycles", lambda o: o["bus_cycles"][0].__setitem__("lanes", 1)),
            ("queue_reads", lambda o: o["queue_reads"][0].__setitem__(0, "S")),
            ("trace", lambda o: o["trace"].pop(1)),
            ("trace", lambda o: o["trace"][0].__setitem__("qs", "-")),
            ("trace", lambda o: o["trace"][1].__setitem__("address", 0)),
        ]
        for index, (layer, mutate) in enumerate(mutations):
            with self.subTest(mutation=index, layer=layer):
                o = deepcopy(self.observation)
                mutate(o)
                self.assertEqual(self.status(o, layer), "fail")

    def test_only_metadata_justifies_flags_mask(self):
        self.case["expected"]["flags_mask"] = 0xffef  # explicit fixture: AF undefined
        self.observation["regs"]["flags"] ^= 0x10
        self.assertEqual(self.status(self.observation, "architecture"), "pass")
        self.observation["regs"]["flags"] ^= 1
        self.assertEqual(self.status(self.observation, "architecture"), "fail")

    def test_absent_layer_is_not_a_pass(self):
        self.observation["layers"] = ["architecture"]
        self.assertEqual(self.status(self.observation, "trace"), "not-run")

    def test_physical_layers_need_window_clock_and_queue_qualification(self):
        self.observation["qualification"]["queue_mode"] = "cold"
        self.assertEqual(self.status(self.observation, "trace"), "fail")
        self.assertEqual(self.status(self.observation, "architecture"), "pass")

    def test_failed_execution_cannot_pass(self):
        self.observation["status"] = "timeout"
        self.assertEqual(self.status(self.observation, "architecture"), "fail")

    def test_wrong_identity_rejected(self):
        for field in ("id", "test_hash", "schema"):
            with self.subTest(field=field):
                o = deepcopy(self.observation)
                o[field] = "wrong"
                with self.assertRaises(ValueError):
                    bank.compare(self.case, o)

    def test_missing_extra_duplicate_responses_rejected(self):
        for observations in ([], [self.observation, self.observation], [dict(self.observation, id="extra")]):
            with self.subTest(count=len(observations)):
                with self.assertRaises(ValueError):
                    bank.report([self.case], observations, {"role": "selftest"})

    def test_unchanged_register_and_memory_are_still_checked(self):
        self.assertEqual(self.case["expected"]["regs"]["ds"], 0)
        self.assertEqual(self.case["expected"]["ram"], [[0x12340, 0x12], [0x12341, 0x34]])

    def test_original_and_prefix_queue_reads_preserved(self):
        raw = deepcopy(self.case["original"])
        raw["cycles"].insert(0, cycle("Ti", qs="F", byte=0x26))
        normalized = bank.normalize(raw, "A1", {"opcodes": {"A1": {}}})
        self.assertEqual(normalized["expected"]["queue_reads"], [["F", 0x26], ["F", 0xa1]])
        self.assertEqual(normalized["original"], raw)
        self.assertNotIn("expected", bank.request(normalized))
        self.assertEqual(bank.request(normalized)["query_ram"], [0x12340, 0x12341])


class SourceAndAdapterTests(unittest.TestCase):
    def test_metadata_rejects_wrong_cpu_and_8088_specimen(self):
        m = deepcopy(bank.SOURCES["sst8086"]["metadata"])
        bank.validate_metadata(m)
        for field, value in (("cpu", "8088"), ("cpu_detail", "AMD D8088"), ("version", "2.0.0")):
            with self.subTest(field=field):
                changed = dict(m, **{field: value})
                with self.assertRaises(ValueError):
                    bank.validate_metadata(changed)

    def test_tampered_or_unregistered_file_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / "A1.json.gz"
            p.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                bank.checked_file(p)

    def test_coremach_cold_queue_and_explicit_query_count(self):
        case = fixture()
        encoded = cm.encode(case).split()
        self.assertEqual(encoded[0], "H")
        self.assertEqual(encoded[20:22], ["0", "2"])
        self.assertEqual(encoded[-1], "Q")

    def test_coremach_truncated_response_is_error(self):
        with self.assertRaises(ValueError):
            cm.decode(fixture(), "H 0 1 0000")


if __name__ == "__main__":
    unittest.main()
