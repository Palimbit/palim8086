# SPDX-License-Identifier: GPL-2.0-or-later
"""Drive the original standalone RTL with the existing common host bank.

The RTL/C++ bridge are original GPL-3.0-or-later code. This host adapter uses the GPL common
comparators, preserves their provenance and never reports CPU ISA execution.
"""
from __future__ import annotations
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable

from collections import Counter, deque
import json
import os
from pathlib import Path
from queue import Queue, Empty
import random
import subprocess
from threading import Thread

from cpu_common import compare, load_cases, operand_bytes
from cpu_transport import SyntheticMemory

FIELDS = ("valid", "byte", "count", "contents", "cs", "ip", "fetch_ip", "op_ready",
          "response_valid", "response_data", "bus_valid", "cancel", "kind", "address", "lanes", "data", "phase")
INPUTS = ("reset", "enable", "redirect", "cs", "ip", "take", "op_valid", "write", "io", "word",
          "segment", "offset", "data", "response_ready", "hold", "complete", "read_data")
KINDS = ("C", "R", "W", "I", "O")


class Biu:
    def __init__(self, executable: Path, latency=0, initial=(), trace_path=None):
        self.trace_path = trace_path
        self.trace = []
        environment = dict(os.environ)
        environment = dict(ENV)
        self.process = subprocess.Popen([str(executable.resolve())], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1, env=environment)
        self.lines = Queue()
        def read_lines():
            for line in self.process.stdout: self.lines.put(line)
            self.lines.put('')
        self.reader = Thread(target=read_lines, daemon=True)
        self.reader.start()
        self.memory = SyntheticMemory(latency, initial)
        self.io_memory = SyntheticMemory(latency)
        self.output = dict.fromkeys(FIELDS, 0)
        self.expected = deque()
        self.bus = []
        self.pending_cycle = None
        self.generation = 0
        self.transaction = 0
        self.ticks = 0
        self.popped = []
        self.responses = []
        self.model_cs, self.model_ip, self.model_fetch = 0xffff, 0, 0
        self.operand_cycles = deque()
        self.inputs = dict.fromkeys(INPUTS, 0)
        self.inputs["response_ready"] = 1
        self.step(reset=1)
        self.step(reset=0)

    def step(self, **signals):
        if 'address' in signals:
            physical = signals.pop('address') & 0xfffff
            io = signals.get('io',self.inputs['io'])
            signals.setdefault('segment', 0 if io else physical >> 4)
            signals.setdefault('offset', physical & (0xffff if io else 15))
        inputs = dict(self.inputs)
        inputs.update(signals)
        inputs["complete"] = inputs["read_data"] = 0
        old = self.output
        reset, redirect = inputs["reset"], inputs["redirect"]
        if reset:
            self.memory.tick(reset=True)
            self.io_memory.tick(reset=True)
            self.expected.clear()
            self.pending_cycle = None
            self.generation += 1
            self.model_cs, self.model_ip, self.model_fetch = 0xffff, 0, 0
            self.operand_cycles.clear()
        else:
            if redirect:
                self.generation += 1
                self.expected.clear()
                self.model_cs, self.model_ip, self.model_fetch = inputs['cs'], inputs['ip'], inputs['ip']
            elif inputs["take"] and old["valid"]:
                if not self.expected or old["byte"] != self.expected.popleft():
                    raise AssertionError("BIU consumed wrong byte")
                self.popped.append(old["byte"])
                self.model_ip = (self.model_ip+1)&0xffff
            if inputs['op_valid'] and old['op_ready']:
                kind = ('O' if inputs['write'] else 'I') if inputs['io'] else ('W' if inputs['write'] else 'R')
                segment, offset = inputs['segment'], inputs['offset']
                def physical(o): return o if inputs['io'] else ((segment<<4)+o)&0xfffff
                lanes = 2 if offset&1 else (3 if inputs['word'] else 1)
                data = (inputs['data']&255)<<8 if offset&1 else inputs['data']
                self.operand_cycles.append((kind,physical(offset),lanes,data))
                if inputs['word'] and offset&1:
                    self.operand_cycles.append((kind,physical((offset+1)&0xffff),1,inputs['data']>>8))
            if old["response_valid"] and inputs["response_ready"]:
                self.responses.append(old["response_data"])
            if old["phase"] == 1:
                if self.pending_cycle is not None:
                    raise AssertionError("overlapping bus cycles")
                self.transaction += 1
                self.pending_cycle = {"kind": KINDS[old["kind"]], "address": old["address"],
                    "lanes": old["lanes"], "data": None, "t1": self.ticks, "sample": None, "t4": None,
                    "payload": (old["kind"], old["address"], old["lanes"], old["data"]), "epoch": self.generation - bool(redirect)}
            if old["bus_valid"]:
                payload = (old["kind"], old["address"], old["lanes"], old["data"])
                if self.pending_cycle is None or payload != self.pending_cycle["payload"]:
                    raise AssertionError("BIU request changed during active cycle")
            if old["phase"] in (3, 4):
                # Synthetic transport latency starts at the data phase. These
                # are abstract completion waits, not electrical READY sampling.
                t = self.pending_cycle
                backend = self.io_memory if t['kind'] in ('I','O') else self.memory
                reply = backend.tick({"id": self.transaction, "kind": "W" if t["kind"] in ("W", "O") else "R",
                    "address": old["address"], "lanes": old["lanes"], "data": old["data"]})
                if reply is not None:
                    inputs["complete"] = 1
                    inputs["read_data"] = reply["data"]
                    t["sample"] = self.ticks
                    t["data"] = reply["data"]
                    if t["kind"] == "C" and t["epoch"] == self.generation and not redirect:
                        for _, _, byte in operand_bytes([dict(t, kind="R")]):
                            self.expected.append(byte)
            if old["phase"] == 5:
                if self.pending_cycle is None:
                    raise AssertionError("T4 without cycle")
                self.pending_cycle["t4"] = self.ticks
                self.bus.append({k: v for k, v in self.pending_cycle.items() if k not in ("payload", "epoch")})
                self.pending_cycle = None
        line = " ".join(str(int(inputs[name])) for name in INPUTS)
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()
        try:
            response = self.lines.get(timeout=5)
        except Empty as error:
            self.process.kill()
            self.process.wait(timeout=5)
            raise RuntimeError('RTL bridge tick timeout') from error
        if not response:
            raise RuntimeError("RTL bridge stopped: " + self.process.stderr.read()[:1000])
        values = response.split()
        if len(values) != len(FIELDS):
            raise RuntimeError("invalid RTL bridge response: " + response)
        self.output = dict(zip(FIELDS, map(int, values), strict=True))
        if self.output['phase']==1:
            kind = KINDS[self.output['kind']]
            address, lanes = self.output['address'], self.output['lanes']
            if kind=='C':
                if address != ((self.model_cs<<4)+self.model_fetch)&0xfffff or lanes != (2 if self.model_fetch&1 else 3):
                    raise AssertionError('BIU fetch address/lanes differ from independent stream model')
                self.model_fetch = (self.model_fetch + (1 if lanes==2 else 2))&0xffff
            else:
                if not self.operand_cycles:
                    raise AssertionError('unexpected or repeated operand bus cycle')
                expected_kind, expected_address, expected_lanes, expected_data = self.operand_cycles.popleft()
                if (kind,address,lanes) != (expected_kind,expected_address,expected_lanes):
                    raise AssertionError('BIU operand address/kind/lanes mismatch')
                mask = (255 if lanes&1 else 0) | (0xff00 if lanes&2 else 0)
                if kind in ('W','O') and (self.output['data']&mask) != (expected_data&mask):
                    raise AssertionError('BIU operand write-data lane mismatch')
        if (self.output['cs'],self.output['ip'],self.output['fetch_ip']) != (self.model_cs,self.model_ip,self.model_fetch):
            raise AssertionError('BIU segment/consume/fetch pointer mismatch')
        observed = [(self.output["contents"] >> (8*i)) & 255 for i in range(self.output["count"])]
        if self.output["count"] > 6 or observed != list(self.expected):
            raise AssertionError(f"BIU queue snapshot differs tick={self.ticks}: {observed} expected={list(self.expected)}")
        if self.output["valid"] != bool(self.expected) and not (reset or redirect):
            raise AssertionError("BIU queue valid mismatch")
        if self.trace_path:
            self.trace.append({"tick": self.ticks, "input": inputs, "output": self.output})
        self.inputs = dict(inputs)
        # Commands are pulses; sustained request/response fields are explicit.
        for name in ("reset", "redirect", "take", "op_valid"):
            self.inputs[name] = 0
        self.ticks += 1
        return self.output

    def wait(self, predicate, limit=200):
        for _ in range(limit):
            if predicate(self.output):
                return
            self.step()
        raise AssertionError("BIU watchdog")

    def operand(self, address, *, word=False, write=False, io=False, data=0, segment=None, offset=None):
        self.wait(lambda o: o["op_ready"])
        if segment is None: segment = 0 if io else (address & 0xfffff) >> 4
        if offset is None: offset = address & (0xffff if io else 15)
        assert (offset if io else ((segment<<4)+offset)&0xfffff) == address & (0xffff if io else 0xfffff)
        self.step(op_valid=1, segment=segment, offset=offset, word=word, write=write, io=io, data=data)
        self.wait(lambda o: o["response_valid"])
        result = self.output["response_data"]
        self.step()
        self.wait(lambda o: o["phase"] == 0)
        return result

    def close(self):
        if self.trace_path:
            self.trace_path.parent.mkdir(parents=True, exist_ok=True)
            self.trace_path.write_text("".join(json.dumps(t)+"\n" for t in self.trace), encoding="utf-8")
        self.process.stdin.close()
        self.process.wait(timeout=5)
        self.reader.join(timeout=5)
        error = self.process.stderr.read()
        self.process.stdout.close()
        self.process.stderr.close()
        if self.process.returncode:
            raise RuntimeError(f"RTL bridge exit={self.process.returncode}: {error[:1000]}")


def directed(executable: Path, trace_dir: Path):
    results = []
    def fixture(name, latency, action, initial=()):
        dut = Biu(executable, latency, initial, trace_dir/(name+f"-{latency}.jsonl"))
        try:
            action(dut)
            results.append({"name": name, "latency": latency, "ticks": dut.ticks, "bus_cycles": len(dut.bus), "status": "pass"})
        finally:
            dut.close()

    def fill(d):
        d.step(enable=1, redirect=1, cs=0x1000, ip=0)
        d.wait(lambda o: o["count"] == 6)
        d.wait(lambda o: o["phase"] == 0)
        assert len(d.bus) == 3 and d.output["fetch_ip"] == 6
        d.step(enable=0)
        for _ in range(6): d.step(take=1)
        assert d.popped == [0x11,0x22,0x33,0x44,0x55,0x66]
        assert d.output["ip"] == 6 and d.output["count"] == 0

    def odd(d):
        d.step(enable=1, redirect=1, cs=0x1000, ip=1)
        d.wait(lambda o: o["count"] == 5)
        d.wait(lambda o: o["phase"] == 0)
        for _ in range(4): d.step()
        assert d.output["count"] == 5 and len(d.bus) == 3
        assert d.bus[0]["address"] == 0x10001 and d.bus[0]["lanes"] == 2
        d.step(take=1)
        d.wait(lambda o: o["count"] == 6)
        assert d.output["ip"] == 2 and d.output["fetch_ip"] == 8

    def smc(d):
        d.step(enable=1, redirect=1, cs=0x1000, ip=0)
        d.wait(lambda o: o["count"] == 6)
        d.step(enable=0)
        d.operand(0x10000, write=True, data=0x99)
        assert d.output["byte"] == 0x11 and d.memory.memory[0x10000] == 0x99
        d.step(redirect=1, cs=0x1000, ip=0, enable=1)
        d.wait(lambda o: o["valid"])
        assert d.output["byte"] == 0x99

    def operands(d):
        assert d.operand(0x100, word=True) == 0x3412
        assert d.operand(0x101, word=True) == 0x5634
        assert d.operand(0x101) == 0x34
        d.operand(0x101, word=True, write=True, data=0xabcd)
        assert d.memory.memory[0x100:0x104] == b"\x12\xcd\xab\x78"
        d.operand(0xfffff, word=True, write=True, data=0x5678)
        assert d.memory.memory[0xfffff] == 0x78 and d.memory.memory[0] == 0x56
        assert d.operand(0xfffff, word=True) == 0x5678
        d.operand(0x1ffff, word=True, write=True, data=0x9988,segment=0x1000,offset=0xffff)
        assert d.memory.memory[0x1ffff] == 0x88 and d.memory.memory[0x10000] == 0x99
        assert d.memory.memory[0x20000] == 0

    def io_wrap(d):
        d.operand(0xaffff, word=True, write=True, io=True, data=0xbbaa)
        assert d.io_memory.memory[0xffff] == 0xaa and d.io_memory.memory[0] == 0xbb
        assert d.memory.memory[0xffff] == d.memory.memory[0] == 0
        assert [t["address"] for t in d.bus] == [0xffff,0]
        assert all(t["kind"] == "O" for t in d.bus)
        assert d.operand(0xffff, word=True, io=True) == 0xbbaa

    def pause(d):
        for _ in range(6): d.step(take=1)
        assert d.output['ip'] == 0
        d.step(enable=1, redirect=1, cs=0x1000, ip=0)
        d.wait(lambda o: o['phase'] == 1)
        d.step(enable=0)
        d.wait(lambda o: o['phase'] == 0)
        for _ in range(8): d.step()
        assert d.output['count'] == 2 and len(d.bus) == 1
        d.step(enable=1)
        d.wait(lambda o: o['count'] == 6)
        d.step(reset=1, enable=0)
        d.step()
        assert d.output['count'] == 0 and d.output['cs'] == 0xffff

    def redirect_operand(d):
        d.step(op_valid=1, address=0x101, word=1, write=1, data=0xabcd)
        d.wait(lambda o: o['phase'] == 3)
        d.step(redirect=1, cs=0x1234, ip=0x5678)
        d.wait(lambda o: o['response_valid'])
        assert d.output['response_data'] == 0xabcd
        d.step()
        d.wait(lambda o: o['phase'] == 0)
        assert d.memory.memory[0x101:0x103] == b'\xcd\xab'
        assert d.output['cs'] == 0x1234 and d.output['ip'] == d.output['fetch_ip'] == 0x5678
        assert len([e for e in d.memory.events if e['event']=='complete']) == 2

    def wrap_fetch(d):
        d.step(enable=1, redirect=1, cs=0xffff, ip=0x000f)
        d.wait(lambda o: o["count"] == 5)
        d.step(enable=0)
        assert d.bus[0]["address"] == 0xfffff
        d.wait(lambda o: o["phase"] == 0)
        assert d.bus[1]["address"] == 0 and d.bus[2]["address"] == 2
        d.step(redirect=1, cs=0x1000, ip=0xffff, enable=1)
        d.wait(lambda o: o["count"] == 5)
        d.step(enable=0)
        d.wait(lambda o: o["phase"] == 0)
        assert [t["address"] for t in d.bus[-3:]] == [0x1ffff,0x10000,0x10002]
        assert d.output["fetch_ip"] == 4

    def backpressure(d):
        d.step(response_ready=0)
        d.step(op_valid=1, address=0x100, word=1)
        d.wait(lambda o: o["response_valid"])
        response = d.output["response_data"]
        d.step(op_valid=1, address=0x102)
        for _ in range(12):
            assert d.output["response_valid"] and d.output["response_data"] == response
            assert not d.output["op_ready"]
            d.step()
        d.step(response_ready=1)
        assert [e['event'] for e in d.memory.events if e['event'] != 'reset'] == ['accept','complete']

    def arbitration(d):
        d.step(enable=1, redirect=1, cs=0x1000, ip=0)
        d.wait(lambda o: o["phase"] in (3,4))
        d.step(op_valid=1, address=0x100, word=1)
        d.wait(lambda o: o["response_valid"])
        d.wait(lambda o: len(d.bus) >= 2)
        assert [t["kind"] for t in d.bus[:2]] == ["C","R"]

    def hold_split(d):
        # HOLD from the first byte's T4 on: the second byte waits, and the
        # first is not repeated. The operand model in step() rejects any
        # extra cycle.
        for io in (0,1):
            backend = d.io_memory if io else d.memory
            for write, value in ((1,0xabcd),(0,0xabcd)):
                before = len(d.bus)
                d.step(op_valid=1, segment=0, offset=0x101, word=1, io=io, write=write, data=value if write else 0)
                d.wait(lambda o: o['phase'] == 5)
                d.step(hold=1)
                for _ in range(9):
                    assert d.output['phase'] == 0 and not d.output['response_valid'] and not d.output['op_ready']
                    d.step(hold=1)
                d.step(hold=0)
                assert d.output['phase'] == 1 and d.output['address'] == 0x102 and d.output['lanes'] == 1
                d.wait(lambda o: o['response_valid'])
                assert d.output['response_data'] == value
                d.step()
                d.wait(lambda o: o['phase'] == 0)
                assert [t['address'] for t in d.bus[before:]] == [0x101,0x102]
                assert backend.memory[0x101:0x103] == b'\xcd\xab'

    def hold_whole(d):
        # HOLD in other T4 states and before an operand only delays the launch.
        d.step(op_valid=1, address=0x100, word=1)
        d.wait(lambda o: o['phase'] == 5)
        for _ in range(4): d.step(hold=1)
        d.step(hold=1, op_valid=1, address=0x101, word=1)
        for _ in range(4):
            assert d.output['phase'] == 0
            d.step(hold=1)
        d.step(hold=0)
        d.wait(lambda o: o['response_valid'])
        assert d.output['response_data'] == 0x5634
        d.step()
        d.wait(lambda o: o['phase'] == 0)
        assert [t['address'] for t in d.bus] == [0x100,0x101,0x102]

    initial = [(0x10000+i, (i+1)*0x11) for i in range(8)]
    data = [(0x100,0x12),(0x101,0x34),(0x102,0x56),(0x103,0x78)]
    for latency in (0,1,7):
        for name, action, memory in (("six-byte-fill",fill,initial),("odd-fetch",odd,initial),
                ("self-modifying",smc,initial),("operand-lanes-wrap",operands,data),
                ("io-wrap",io_wrap,()),("fetch-wrap",wrap_fetch,()),
                ("response-backpressure",backpressure,data),("operand-priority",arbitration,data),
                ('pause-and-warm-reset',pause,initial),('redirect-retains-operand',redirect_operand,data),
                ('hold-in-split-operand',hold_split,data),('hold-between-operands',hold_whole,data)):
            fixture(name,latency,action,memory)
        for selected_phase in (1,2,3,4,5):
            if selected_phase == 4 and latency == 0: continue
            def redirects(d, phase=selected_phase):
                d.step(enable=1, redirect=1, cs=0x1000, ip=0)
                d.wait(lambda o: o["phase"] == phase)
                d.step(redirect=1, cs=0x2000, ip=0)
                d.step(redirect=1, cs=0x3000, ip=0)  # catches toggling epoch wrap
                d.wait(lambda o: o["valid"])
                assert d.output["cs"] == 0x3000 and d.output["byte"] == 0x77
            fixture(f"redirect-phase-{selected_phase}",latency,redirects,initial+[(0x30000,0x77)])
        def reset_pending(d):
            d.step(op_valid=1, address=0x100, word=1, write=1, data=0xffff)
            d.wait(lambda o: o["phase"] == (4 if latency else 2))
            d.step(reset=1)
            for _ in range(12): d.step()
            assert d.output["cs"] == 0xffff and d.output["ip"] == d.output["fetch_ip"] == 0
            assert d.output["count"] == 0 and not d.output["response_valid"]
            assert d.memory.memory[0x100:0x102] == b"\x12\x34"
        fixture("reset-pending-write",latency,reset_pending,data)
        if latency:
            def reset_second(d):
                d.step(op_valid=1, address=0x101, word=1, write=1, data=0xabcd)
                d.wait(lambda o: o['phase']==1 and o['address']==0x102)
                d.wait(lambda o: o['phase']==4)
                d.step(reset=1)
                for _ in range(12): d.step()
                assert d.memory.memory[0x101:0x103] == b'\xcd\x56'
                assert not d.output['response_valid']
            fixture('reset-second-half',latency,reset_second,data)
    return results


def stress(executable: Path, cycles=3000):
    results = []
    for latency in (0,1,7):
        generator = random.Random(0x8086+latency)
        dut = Biu(executable,latency,[(0x10000+i,(i*37)&255) for i in range(256)])
        pending_result = None
        coverage = Counter()
        try:
            dut.step(enable=1,redirect=1,cs=0x1000,ip=0)
            for tick in range(cycles):
                old = dict(dut.output)
                signals = {'response_ready':int(generator.randrange(4)!=0), 'take':int(generator.randrange(4)==0)}
                if tick in (1000,2200):
                    signals.update(reset=1)
                    if pending_result is not None: coverage['cancelled_requests'] += 1
                    pending_result = None
                    coverage['resets'] += 1
                else:
                    if generator.randrange(97)==0:
                        signals.update(redirect=1,cs=generator.randrange(65536),ip=generator.randrange(65536))
                        coverage['redirects'] += 1
                    if old['response_valid'] and signals['response_ready']:
                        assert pending_result == old['response_data'], 'random operand result'
                        pending_result = None
                        coverage['responses'] += 1
                    if old['op_ready'] and generator.randrange(16)==0:
                        io, word, write = generator.randrange(2), generator.randrange(2), generator.randrange(2)
                        segment, offset, data = generator.randrange(65536), generator.randrange(65536), generator.randrange(65536)
                        if generator.randrange(5)==0: offset=0xffff
                        signals.update(op_valid=1,io=io,word=word,write=write,segment=segment,offset=offset,data=data)
                        mask = 0xffff if io else 0xfffff
                        backend = dut.io_memory if io else dut.memory
                        a = (offset if io else (segment<<4)+offset) & mask
                        second = ((offset+1)&0xffff) if io else ((segment<<4)+((offset+1)&0xffff)) & mask
                        pending_result = (data & (0xffff if word else 0xff)) if write else \
                            backend.memory[a] | ((backend.memory[second] << 8) if word else 0)
                        coverage['requests'] += 1
                        coverage['odd_words' if word and a&1 else 'other_operands'] += 1
                dut.step(**signals)
                if old['response_valid'] and not signals['response_ready'] and not signals.get('reset'):
                    assert dut.output['response_valid'] and dut.output['response_data'] == old['response_data']
                    coverage['held_responses'] += 1
                if old['valid'] and signals['take'] and not signals.get('reset') and not signals.get('redirect'):
                    coverage['consumed_bytes'] += 1
            # Drain the tail and account for every accepted request, including
            # cancellation by reset. An unfinished final request is not a pass.
            for _ in range(300):
                if dut.output['response_valid']:
                    assert pending_result == dut.output['response_data'], 'random tail result'
                    pending_result = None
                    coverage['responses'] += 1
                dut.step(enable=0,take=0,response_ready=1)
                if pending_result is None and dut.output['phase']==0: break
            else: raise AssertionError('random tail watchdog')
            assert coverage['requests'] == coverage['responses']+coverage['cancelled_requests']
            assert not dut.operand_cycles
            assert coverage['requests']>30 and coverage['odd_words']>5 and coverage['held_responses']>5
            results.append({'latency':latency,'random_iterations':cycles,'ticks':dut.ticks,'coverage':dict(coverage),'status':'pass'})
        finally: dut.close()
    return results


def replay(executable: Path, corpus: Path, limit=None):
    results, failures, counts = [], [], Counter()
    # Reuse one simulator process but RESET before every case; memory objects
    # are freshly allocated per record. No architectural CPU step is claimed.
    dut = Biu(executable)
    try:
        for case in load_cases(corpus,limit):
            dut.step(reset=1)
            dut.step(reset=0, enable=0)
            dut.memory = SyntheticMemory(0, case["initial"]["ram"])
            dut.bus.clear()
            transfers = [t for t in case["expected"]["bus_cycles"] if t["kind"] != "C" and t["data"] is not None]
            if case["source"]["opcode"] == "A1":
                expected = case["expected"]["operand_bytes"]
                segment_name = 'ds'
                for byte in case['bytes']:
                    if byte==0xa1: break
                    segment_name = {0x26:'es',0x2e:'cs',0x36:'ss',0x3e:'ds'}.get(byte,segment_name)
                segment = case['initial']['regs'][segment_name]
                offset = case['bytes'][-2] | (case['bytes'][-1]<<8)
                value = dut.operand(expected[0][1], word=True,segment=segment,offset=offset)
                if offset == 0xffff: counts['segment_offset_ffff_word_reads'] += 1
                assert value == case["expected"]["regs"]["ax"], case["id"]
                counts["word_read_requests"] += 1
            else:
                for t in transfers:
                    high = t["lanes"] == 2
                    value = (t["data"] >> 8) if high else t["data"]
                    dut.operand(t["address"], word=t["lanes"] == 3, write=t["kind"] == "W", data=value)
                    counts["byte_operand_requests"] += 1
            observation = {"schema":"pc1512-cpu-observation-v1","id":case["id"],
                "test_hash":case["source"]["test_hash"],"status":"ok","layers":["operand_bytes"],
                "operand_bytes":operand_bytes(dut.bus)}
            result = compare(case,observation)
            if result["layers"]["operand_bytes"]["status"] != "pass": failures.append(result)
            counts["cases_with_operands" if transfers else "cases_without_operands"] += 1
            counts["physical_operand_cycles"] += len(dut.bus)
            results.append(observation)
    finally:
        dut.close()
    return {"kind":"SST8086 operand replay through standalone BIU", "cases":len(results),
            "counts":dict(counts),"failures":failures,"cpu_instructions_executed":0,
            "limits":["Fixture supplies segment/offset and write data; no CPU decode/ALU/EA execution; A1 uses original moffs and segment prefix",
                      "cold queue, prefetch disabled; no SST full trace, QS or instruction timing comparison"]}, results
