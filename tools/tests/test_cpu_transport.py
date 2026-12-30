# SPDX-License-Identifier: GPL-3.0-or-later
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cpu_transport import SyntheticMemory


def write(identifier=1, address=0x100, lanes=3, data=0x3412):
    return {"id": identifier, "kind": "W", "address": address, "lanes": lanes, "data": data}


class SyntheticTransportTests(unittest.TestCase):
    def test_io_has_separate_namespace_and_high_lane(self):
        memory = SyntheticMemory(initial=[[0xffff, 0x11], [0, 0x22]])
        output = dict(write(address=0xffff, lanes=2, data=0xab00), kind='O')
        memory.tick(output)
        self.assertEqual(memory.io[0xffff], 0xab)
        self.assertEqual(memory.memory[0xffff], 0x11)
        result = memory.tick(dict(output, id=2, kind='I', data=0))
        self.assertEqual(result['data'], 0xab00)
        self.assertEqual(memory.tick(dict(output, id=3, kind='I', address=0, lanes=1))['data'], 255)

    def test_io_wait_reset_cancels_without_modifying_port(self):
        memory = SyntheticMemory(7)
        memory.tick(dict(write(), kind='O'))
        memory.tick(reset=True)
        self.assertEqual(memory.io[0x100:0x102], b'\xff\xff')
        self.assertEqual(memory.memory[0x100:0x102], b'\0\0')

    def test_zero_one_seven_delays_exactly_one_side_effect(self):
        for latency in (0, 1, 7):
            with self.subTest(latency=latency):
                memory = SyntheticMemory(latency)
                for _ in range(latency):
                    self.assertIsNone(memory.tick(write()))
                    self.assertEqual(memory.memory[0x100:0x102], b"\0\0")
                self.assertEqual(memory.tick(write())["data"], 0x3412)
                memory.tick()
                self.assertEqual(memory.memory[0x100:0x102], b"\x12\x34")
                self.assertEqual([e["event"] for e in memory.events], ["accept", "complete"])

    def test_reset_cancels_pending_without_late_response(self):
        memory = SyntheticMemory(7)
        memory.tick(write())
        memory.tick(reset=True)
        for _ in range(12):
            self.assertIsNone(memory.tick())
        self.assertEqual(memory.memory[0x100:0x102], b"\0\0")
        self.assertNotIn("complete", [e["event"] for e in memory.events])

    def test_reset_preserves_completed_write_and_new_generation(self):
        memory = SyntheticMemory()
        memory.tick(write())
        memory.tick(reset=True)
        reply = memory.tick(write(data=0x7856))
        self.assertEqual(reply["generation"], 1)
        self.assertEqual(memory.memory[0x100:0x102], b"\x56\x78")

    def test_changed_address_lane_data_kind_or_id_rejected(self):
        for field, value in (("address", 0x102), ("lanes", 1), ("data", 0), ("kind", "R"), ("id", 2)):
            with self.subTest(field=field):
                memory = SyntheticMemory(7)
                memory.tick(write())
                changed = deepcopy(write())
                changed[field] = value
                with self.assertRaises(ValueError):
                    memory.tick(changed)
                self.assertEqual(memory.memory[0x100:0x102], b"\0\0")

    def test_withdrawn_and_repeated_request_rejected(self):
        memory = SyntheticMemory(1)
        memory.tick(write())
        with self.assertRaises(ValueError):
            memory.tick()
        memory.tick(write())
        with self.assertRaises(ValueError):
            memory.tick(write())

    def test_high_low_lanes_and_top_address_without_neighbor_write(self):
        memory = SyntheticMemory()
        memory.tick(write(address=0xfffff, lanes=2, data=0xab00))
        memory.tick(write(2, 0, 1, 0xcd))
        self.assertEqual(memory.memory[0xffffe:], b"\0\xab")
        self.assertEqual(memory.memory[:2], b"\xcd\0")
        reply = memory.tick({"id": 3, "kind": "R", "address": 0xfffff, "lanes": 2, "data": 0})
        self.assertEqual(reply["data"], 0xab00)

    def test_invalid_lane_combination_rejected(self):
        for address, lanes in ((1, 3), (1, 1), (0, 2), (0, 0)):
            with self.subTest(address=address, lanes=lanes):
                with self.assertRaises(ValueError):
                    SyntheticMemory().tick(write(address=address, lanes=lanes))

    def test_invalid_initial_memory_and_boolean_lane_rejected(self):
        for initial in ([[-1, 0]], [[0, 256]], [[1 << 20, 0]]):
            with self.subTest(initial=initial):
                with self.assertRaises(ValueError):
                    SyntheticMemory(initial=initial)
        with self.assertRaises(ValueError):
            SyntheticMemory().tick(write(lanes=True))


if __name__ == "__main__":
    unittest.main()
