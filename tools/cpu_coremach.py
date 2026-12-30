# SPDX-License-Identifier: GPL-2.0-or-later
"""CoreMach's explicit Intel8088 profile as a shared-ISA differential reference.

Adapted protocol from CoreMach run_8088_conformance.py/vector_runner.c; see
verification/8086/PROVENANCE.md. Never loads a six-byte queue into an 8088.
"""
from __future__ import annotations
from toolchain import ROOT,VL,IV,QB,ENV,MAKE,CXXFLAGS,executable

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess

from cpu_common import ROOT, REGISTERS, SOURCES, load_cases, report, sha256, write_json


def encode(case: dict) -> str:
    fields = ["H", *(f"{case['initial']['regs'][n]:x}" for n in REGISTERS)]
    memory = case["initial"].get("ram", [])
    fields.append(str(len(memory)))
    for address, value in memory:
        fields.extend((f"{address:x}", f"{value:x}"))
    fields.extend(("0", str(len(case["expected"]["ram"]))))  # cold 8088 queue
    fields.extend(f"{address:x}" for address, _ in case["expected"]["ram"])
    return " ".join(fields) + "\nQ\n"


def decode(case: dict, response: str) -> dict:
    fields = iter(response.split())
    try:
        if next(fields) != "H":
            raise ValueError("wrong reference response")
        status, _ticks = int(next(fields)), int(next(fields))
        registers = {name: int(next(fields), 16) for name in REGISTERS}
        count = int(next(fields))
        if count != len(case["expected"]["ram"]):
            raise ValueError("wrong memory observation count")
        memory = [[address, int(next(fields), 16)] for address, _ in case["expected"]["ram"]]
        queue_count = int(next(fields))
        for _ in range(queue_count):
            int(next(fields), 16)
        int(next(fields), 16)  # 8088 fetch pointer, not an 8086 trace observation
        event_count = int(next(fields))
        for _ in range(event_count):
            next(fields), int(next(fields), 16)
        transfers = []
        for _ in range(int(next(fields))):
            kind, address, value = next(fields), int(next(fields), 16), int(next(fields), 16)
            if kind not in ("R", "W", "I", "O") or not 0 <= value <= 255:
                raise ValueError("invalid reference byte transfer")
            transfers.append([kind, address, value])
        for _ in range(int(next(fields))):
            next(fields), next(fields)  # 8088 phases deliberately not asserted
        if list(fields):
            raise ValueError("extra reference output")
    except (StopIteration, OverflowError) as exc:
        raise ValueError("truncated reference response") from exc
    return {"schema": "pc1512-cpu-observation-v1", "id": case["id"],
            "test_hash": case["source"]["test_hash"], "status": "ok" if status == 0 else "error",
            "layers": ["architecture", "operand_bytes"], "regs": registers, "ram": memory,
            "operand_bytes": transfers}


def run_case(runner: Path, case: dict) -> dict:
    # A fresh process per vector guarantees clean memory, pending controls and
    # queue. No state from one randomized vector can leak into another.
    result = subprocess.run([str(runner.resolve()), "--model", "intel-8088"],
                            input=encode(case), text=True, capture_output=True, timeout=5)
    if result.returncode:
        raise RuntimeError(f"reference failed for {case['id']}: {result.returncode}: {result.stderr[:300]}")
    return decode(case, result.stdout)


def verify_source(snapshot: Path) -> dict:
    reviewed = json.loads((ROOT / "verification/8086/coremach-source-sha256.json").read_text())
    hashes = reviewed["files"]
    if reviewed["commit"] != SOURCES["coremach"]["commit"]:
        raise ValueError("unexpected reference revision")
    for path, expected in hashes.items():
        if sha256(snapshot / path) != expected:
            raise ValueError(f"reference source changed: {path}")
    return hashes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", required=True, type=Path)
    parser.add_argument("--runner", required=True, type=Path)
    parser.add_argument("--source", required=True, type=Path, help="scanned pinned source snapshot")
    parser.add_argument("--output", required=True, type=Path, help="report JSON; sibling observations/subject files also written")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if not 1 <= args.workers <= 16 or (args.limit is not None and not 1 <= args.limit <= 2000):
        parser.error("workers=1..16; limit=1..2000")
    sources = verify_source(args.source)
    cases = load_cases(args.corpus, args.limit)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        observations = list(pool.map(lambda c: run_case(args.runner, c), cases))
    subject = {"name": "CoreMach intel-8088 functional reference", "role": "differential-reference",
               "commit": SOURCES["coremach"]["commit"], "runner_sha256": sha256(args.runner),
               "source_sha256": sources, "adapter_sha256": sha256(Path(__file__)),
               "queue_mode": "cold 8088; SST queue not loaded", "fresh_process_per_case": True,
               "timing_oracle": False, "candidate_cpu_tested": False}
    result = report(cases, observations, subject)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.with_suffix(".observations.jsonl").write_text("".join(json.dumps(o) + "\n" for o in observations), encoding="utf-8")
    write_json(args.output.with_suffix(".subject.json"), subject)
    write_json(args.output, result)
    print(json.dumps({"cases": len(cases), "layers": result["layers"], "failures": len(result["failures"])}))
    return 1 if result["failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
