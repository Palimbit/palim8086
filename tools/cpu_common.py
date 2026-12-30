# SPDX-License-Identifier: GPL-2.0-or-later
"""Candidate-independent 8086 verification. See verification/8086/PROVENANCE.md."""
from __future__ import annotations
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable

import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = json.loads((ROOT / "verification/8086/sources.json").read_text())
REGISTERS = ("ax", "cx", "dx", "bx", "sp", "bp", "si", "di",
             "es", "cs", "ss", "ds", "ip", "flags")
LAYERS = ("architecture", "operand_bytes", "bus_cycles", "queue_reads", "trace")
KINDS = {"MEMR": "R", "MEMW": "W", "IOR": "I", "IOW": "O", "CODE": "C"}
PHASES = ("T1", "T2", "T3", "Tw", "T4", "Ti")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def integer(value, maximum: int) -> bool:
    return type(value) is int and 0 <= value <= maximum


def validate_metadata(metadata: dict) -> None:
    for field, expected in SOURCES["sst8086"]["metadata"].items():
        if metadata.get(field) != expected:
            raise ValueError(f"unsupported 8086 corpus: {field}")


def checked_file(path: Path) -> None:
    expected = SOURCES["sst8086"]["sha256"].get(path.name)
    if expected is None or sha256(path) != expected:
        raise ValueError(f"unregistered or changed source: {path.name}")


def validate_record(test: dict) -> None:
    if not isinstance(test.get("test_hash"), str) or not integer(test.get("test_num"), 10**9):
        raise ValueError("missing native test_hash/test_num")
    for side in ("initial", "final"):
        state = test[side]
        if side == "initial" and set(state["regs"]) != set(REGISTERS):
            raise ValueError("incomplete initial registers")
        for name, value in state["regs"].items():
            if name not in REGISTERS or not integer(value, 0xffff):
                raise ValueError("invalid register")
        addresses = set()
        for address, value in state.get("ram", []):
            if not integer(address, 0xfffff) or not integer(value, 0xff) or address in addresses:
                raise ValueError("invalid/duplicate memory byte")
            addresses.add(address)
        queue = state.get("queue", [])
        if len(queue) > 6 or any(not integer(x, 255) for x in queue):
            raise ValueError("invalid queue")
    for c in test["cycles"]:
        if len(c) != 11 or c[8] not in PHASES or c[9] not in ("F", "S", "E", "-"):
            raise ValueError("invalid cycle shape/status")
        if not all((integer(c[0], 7), integer(c[1], 0xfffff),
                    integer(c[5], 1), integer(c[6], 0xffff), integer(c[10], 255))):
            raise ValueError("invalid cycle value")


def decode_bus(cycles: list) -> list[dict]:
    """Latch at T1; complete at T3 or LAST Tw, including a capture ending there.

    Keep incomplete trailing fetches in bus_cycles, but they produce no bytes.
    A byte transfer uses its physical lane, never an unconditional low-byte cast.
    """
    result, pending = [], None

    def finish():
        nonlocal pending
        if pending is not None:
            result.append(pending)
            pending = None

    for tick, c in enumerate(cycles):
        phase = c[8]
        if phase == "T1":
            if pending is not None:
                raise ValueError("new T1 before prior T4")
            kind = KINDS.get(c[7])
            if kind is None:
                continue  # INTA/HALT have separate future directed gates.
            if not c[0] & 1:
                raise ValueError("T1 without ALE")
            address = c[1] & (0xffff if kind in ("I", "O") else 0xfffff)
            lanes = (1 if address & 1 == 0 else 0) | (2 if c[5] == 0 else 0)
            if not lanes:
                raise ValueError("bus cycle has no active lane")
            pending = {"kind": kind, "address": address, "lanes": lanes,
                       "data": None, "t1": tick, "sample": None, "t4": None}
        elif pending is not None:
            if phase in ("T3", "Tw"):
                mask = (0xff if pending["lanes"] & 1 else 0) | (0xff00 if pending["lanes"] & 2 else 0)
                pending["data"] = c[6] & mask
                pending["sample"] = tick
            elif phase == "T4":
                pending["t4"] = tick
                if pending["data"] is None:
                    raise ValueError("T4 without a data sample")
                finish()
    finish()
    return result


def operand_bytes(transfers: list[dict]) -> list[list]:
    result = []
    for t in transfers:
        if t["kind"] == "C" or t["data"] is None:
            continue
        address_mask = 0xffff if t["kind"] in ("I", "O") else 0xfffff
        base = t["address"] & ~1
        for lane in (0, 1):
            if t["lanes"] & (1 << lane):
                result.append([t["kind"], (base + lane) & address_mask,
                               (t["data"] >> (lane * 8)) & 0xff])
    return result


def trace_projection(cycles: list) -> list[dict]:
    """Compare defined samples only; retain clock index and every supplied phase.

    AD address is valid only at T1; data is sampled only at the completing
    T3/last Tw. QS F/S byte is compared on its recorded (one-clock-late) tick.
    This is the SST signal projection, not all forty physical CPU pins.
    """
    transfers = decode_bus(cycles)
    samples = {t["sample"]: t["data"] for t in transfers if t["sample"] is not None}
    result = []
    for tick, c in enumerate(cycles):
        row = {"tick": tick, "pins": c[0], "status": c[7], "phase": c[8],
               "mem": c[3], "io": c[4], "qs": c[9]}
        if c[2] != "--":
            row["segment"] = c[2]
        if c[8] == "T1":
            row.update(address=c[1] & (0xffff if c[7] in ("IOR", "IOW") else 0xfffff), bhe_n=c[5])
        if tick in samples:
            row["data"] = samples[tick]
        if c[9] in ("F", "S"):
            row["queue_byte"] = c[10]
        result.append(row)
    return result


def normalize(test: dict, opcode: str, metadata: dict) -> dict:
    validate_record(test)
    primary, _, extension = opcode.partition(".")
    entry = metadata["opcodes"][primary]
    if extension:
        entry = entry["reg"][extension]
    mask = entry.get("flags-mask", 0xffff)
    if not integer(mask, 0xffff):
        raise ValueError("invalid FLAGS mask")
    # Intel leaves AF undefined after the shifts and the corpus masks it, but
    # all its captures of a real chip agree: the carry out of bit 3 of the last
    # step for SHL, zero for SHR, SAR and SETMO. Compare it there.
    if primary in ("D0", "D1", "D2", "D3") and extension in ("4", "5", "6", "7"):
        mask |= 0x10
    registers = {**test["initial"]["regs"], **test["final"]["regs"]}
    ram = dict(test["initial"].get("ram", []))
    ram.update(test["final"].get("ram", []))
    bus = decode_bus(test["cycles"])
    # DIV/IDIV leave arithmetic FLAGS undefined, including those saved by a
    # divide-error interrupt. The corpus masks the register but not its stack
    # copy. Propagate only that documented undefined-bit mask to the two saved
    # bytes; retain exact addresses, order and all defined control bits.
    spill_masks = {}
    if opcode in ('F6.6', 'F6.7', 'F7.6', 'F7.7', 'D4'):
        r = test['initial']['regs']
        if registers['sp'] == (r['sp'] - 6) & 0xffff:
            for delta, byte_mask in ((2, 0x2a), (1, 0xf7)):
                a = ((r['ss'] << 4) + ((r['sp'] - delta) & 0xffff)) & 0xfffff
                spill_masks[a] = byte_mask
    return {
        "schema": "pc1512-cpu-case-v1", "id": f"sst8086/{opcode}/{test['test_num']}",
        "source": {"kind": "sst8086", "commit": SOURCES["sst8086"]["commit"],
                   "test_hash": test["test_hash"], "test_num": test["test_num"], "opcode": opcode},
        "initial": test["initial"], "bytes": test["bytes"],
        "expected": {"regs": registers, "ram": [[a, v] for a, v in sorted(ram.items())], "flags_mask": mask,
                     "undefined_flag_spill_masks": spill_masks,
                     "operand_bytes": operand_bytes(bus), "bus_cycles": bus,
                     "queue_reads": [[c[9], c[10]] for c in test["cycles"] if c[9] in ("F", "S")],
                     "trace": trace_projection(test["cycles"])},
        "original": test,
    }


def load_cases(corpus: Path, limit: int | None = None, opcodes=("00", "A1")) -> list[dict]:
    checked_file(corpus / "metadata.json")
    metadata = json.loads((corpus / "metadata.json").read_text())
    validate_metadata(metadata)
    cases = []
    if not opcodes or len(set(opcodes)) != len(opcodes):
        raise ValueError("empty or duplicate opcode selection")
    for opcode in opcodes:
        path = corpus / f"{opcode}.json.gz"
        checked_file(path)
        records = json.loads(gzip.decompress(path.read_bytes()))
        if len(records) != 2000:
            raise ValueError("wrong registered sample count")
        cases.extend(normalize(t, opcode, metadata) for t in records[:limit])
    if len({t["id"] for t in cases}) != len(cases):
        raise ValueError("duplicate case identity")
    return cases


def request(case: dict) -> dict:
    return {k: case[k] for k in ("schema", "id", "source", "initial", "bytes")} | {
        "query_ram": [address for address, _ in case["expected"]["ram"]],
        "execution": {"mode": "one-instruction", "queue_mode": "sst-prefilled",
                      "memory_default": 0, "clock_limit": 100000,
                      "trace_boundary": "sst-F-to-next-F"}}


def compare(case: dict, observation: dict) -> dict:
    """Missing layer = not-run; declared but malformed/incorrect layer = fail."""
    if observation.get("schema") != "pc1512-cpu-observation-v1":
        raise ValueError("observation schema mismatch")
    if observation.get("id") != case["id"] or observation.get("test_hash") != case["source"]["test_hash"]:
        raise ValueError("observation identity mismatch")
    declared = observation.get("layers", [])
    if not isinstance(declared, list) or len(set(declared)) != len(declared) or set(declared) - set(LAYERS):
        raise ValueError("invalid claimed layers")
    expected = case["expected"]
    results = {layer: {"status": "not-run"} for layer in LAYERS}
    for layer in declared:
        errors = []
        if observation.get("status") != "ok":
            errors.append("execution did not complete")
        elif layer in ("bus_cycles", "queue_reads", "trace") and observation.get("qualification") != {
                "queue_mode": "sst-prefilled", "boundary": "sst-F-to-next-F", "clock_domain": "cpu"}:
            errors.append("physical-reference boundary/queue/clock not qualified")
        elif layer == "architecture":
            regs = observation.get("regs", {})
            for name in REGISTERS:
                mask = expected["flags_mask"] if name == "flags" else 0xffff
                value = regs.get(name)
                if not integer(value, 0xffff) or value & mask != expected["regs"][name] & mask:
                    errors.append(f"register:{name}")
            memory = observation.get("ram", [])
            if (not isinstance(memory, list) or any(not isinstance(x, list) or len(x) != 2 or
                    not integer(x[0], 0xfffff) or not integer(x[1], 255) for x in memory)):
                errors.append("invalid memory response")
            else:
                actual = dict(memory)
                if len(actual) != len(memory):
                    errors.append("duplicate memory response")
                for address, value in expected["ram"]:
                    byte_mask = expected.get('undefined_flag_spill_masks', {}).get(address, 255)
                    if address not in actual or actual[address] & byte_mask != value & byte_mask:
                        errors.append(f"memory:{address:05x}")
        elif layer == 'bus_cycles' and expected.get('undefined_flag_spill_masks'):
            def defined_data(transfers):
                if not isinstance(transfers, list):
                    return transfers
                result = []
                for transfer in transfers:
                    t = dict(transfer)
                    if t.get('kind') == 'W' and t.get('data') is not None:
                        mask = 0xffff
                        for lane in (0, 1):
                            if t['lanes'] & (1 << lane):
                                address = ((t['address'] & ~1) + lane) & 0xfffff
                                byte_mask = expected['undefined_flag_spill_masks'].get(address, 255)
                                mask &= ~(255 << (8 * lane)) | (byte_mask << (8 * lane))
                        t['data'] &= mask
                    result.append(t)
                return result
            if defined_data(observation.get(layer)) != defined_data(expected[layer]):
                errors.append('bus_cycles:sequence mismatch')
        elif layer == 'operand_bytes':
            actual = observation.get(layer)
            wanted = expected[layer]
            if not isinstance(actual, list) or len(actual) != len(wanted):
                errors.append('operand_bytes:sequence mismatch')
            else:
                for a, e in zip(actual, wanted):
                    if not isinstance(a, list) or len(a) != 3 or a[:2] != e[:2] or not integer(a[2], 255):
                        errors.append('operand_bytes:sequence mismatch');break
                    mask = expected.get('undefined_flag_spill_masks', {}).get(e[1], 255) if e[0] == 'W' else 255
                    if a[2] & mask != e[2] & mask:
                        errors.append('operand_bytes:sequence mismatch');break
        else:
            actual = observation.get(layer)
            if actual != expected[layer]:
                errors.append(f"{layer}:sequence mismatch")
        results[layer] = {"status": "fail" if errors else "pass", "errors": errors}
    return {"id": case["id"], "layers": results}


def report(cases: list[dict], observations: list[dict], subject: dict) -> dict:
    by_id = {o["id"]: o for o in observations}
    if len(by_id) != len(observations) or set(by_id) != {c["id"] for c in cases}:
        raise ValueError("missing, duplicate or extra observations")
    results = [compare(c, by_id[c["id"]]) for c in cases]
    return {"schema": "pc1512-cpu-report-v1", "subject": subject, "cases": len(cases),
            "source_commit": SOURCES["sst8086"]["commit"],
            "layers": {layer: dict(Counter(r["layers"][layer]["status"] for r in results)) for layer in LAYERS},
            "failures": [r for r in results if any(v["status"] == "fail" for v in r["layers"].values())],
            "limitations": ["00/A1 sample only; not full ISA", "CMOS SST specimen differs from documented PC1512 CPU",
                            "not-run is never a CPU pass", "no physical board, fit, VDU or SDRAM validation"]}


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inspect", "export", "compare"))
    parser.add_argument("--corpus", type=Path, required=True, help="pinned external v1 directory")
    parser.add_argument("--limit", type=int, help="cases per opcode (default all 2000)")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--observations", type=Path)
    parser.add_argument("--subject", help="required JSON provenance file when comparing")
    args = parser.parse_args()
    if args.limit is not None and not 1 <= args.limit <= 2000:
        parser.error("limit must be 1..2000")
    cases = load_cases(args.corpus, args.limit)
    if args.action == "export":
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text("".join(json.dumps(request(c)) + "\n" for c in cases), encoding="utf-8")
        print(f"exported {len(cases)} requests, no CPU executed")
    elif args.action == "inspect":
        counts = Counter((t["address"] & 1, t["lanes"]) for c in cases for t in c["expected"]["bus_cycles"] if t["kind"] == "R")
        write_json(args.output, {"kind": "corpus-parser-validation", "cases_parsed": len(cases), "cpu_tests_run": 0,
                                "source_commit": SOURCES["sst8086"]["commit"],
                                "read_cycles_by_A0_lanes": {f"{a}/{b}": n for (a, b), n in sorted(counts.items())}})
        print(f"validated {len(cases)} source records, no CPU executed")
    else:
        if not args.observations or not args.subject:
            parser.error("compare requires --observations and --subject")
        observations = [json.loads(line) for line in args.observations.read_text(encoding="utf-8").splitlines()]
        result = report(cases, observations, json.loads(Path(args.subject).read_text(encoding="utf-8")))
        write_json(args.output, result)
        print(json.dumps(result["layers"]))
        return 1 if result["failures"] else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
