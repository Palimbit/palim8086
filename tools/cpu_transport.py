# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic memory for future CPU adapters; latency is NOT Intel T-state timing.

One outstanding level-held request. Address is the 20-bit physical address;
lanes bit0 selects the even bank and bit1 the odd bank. Read data preserves
physical lane position. Reset cancels pending work, not completed memory writes.
"""
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable
from copy import deepcopy


class SyntheticMemory:
    def __init__(self, latency=0, initial=()):
        if type(latency) is not int or latency < 0:
            raise ValueError("invalid latency")
        self.latency = latency
        self.memory = bytearray(1 << 20)
        for address, value in initial:
            if type(address) is not int or not 0 <= address <= 0xfffff or type(value) is not int or not 0 <= value <= 255:
                raise ValueError("invalid initial memory")
            self.memory[address] = value
        self.io = bytearray([255])*65536
        self.pending = None
        self.seen = set()
        self.events = []
        self.tick_index = -1
        self.generation = 0

    def tick(self, request=None, reset=False):
        self.tick_index += 1
        if reset:
            self.pending = None
            self.generation += 1
            self.events.append({"tick": self.tick_index, "event": "reset", "generation": self.generation})
            return None
        if request is None:
            if self.pending is not None:
                raise ValueError("request withdrawn before completion")
            return None
        if self.pending is None:
            if set(request) != {"id", "kind", "address", "lanes", "data"}:
                raise ValueError("invalid request fields")
            if request["kind"] not in ("R", "W", "I", "O") or type(request["id"]) is not int or request["id"] < 0:
                raise ValueError("invalid request kind/id")
            if (type(request["address"]) is not int or not 0 <= request["address"] <= 0xfffff or
                    type(request["lanes"]) is not int or request["lanes"] not in (1, 2, 3) or type(request["data"]) is not int or
                    not 0 <= request["data"] <= 0xffff):
                raise ValueError("invalid request payload")
            if bool(request["address"] & 1) != (request["lanes"] == 2):
                raise ValueError("A0/lane mismatch")
            identity = (self.generation, request["id"])
            if identity in self.seen:
                raise ValueError("transaction accepted twice")
            self.seen.add(identity)
            self.pending = (deepcopy(request), self.latency)
            self.events.append({"tick": self.tick_index, "event": "accept", "generation": self.generation, **request})
        payload, remaining = self.pending
        if payload != request:
            raise ValueError("request changed before completion")
        if remaining:
            self.pending = (payload, remaining - 1)
            return None
        data = 0
        storage = self.io if payload["kind"] in ("I", "O") else self.memory
        for lane in (0, 1):
            if payload["lanes"] & (1 << lane):
                address = (payload["address"] & ~1) + lane
                if payload["kind"] in ("W", "O"):
                    storage[address] = (payload["data"] >> (8 * lane)) & 255
                data |= storage[address] << (8 * lane)
        response = {"id": payload["id"], "data": data, "generation": self.generation}
        self.events.append({"tick": self.tick_index, "event": "complete", **response})
        self.pending = None
        return response
