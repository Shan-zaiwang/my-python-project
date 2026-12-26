"""Recheck the example with a second implementation, using only Python's stdlib."""
import json
import subprocess
from collections import Counter
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def measure(name):
    raw = subprocess.check_output(["node", "audit.mjs", "sample", name], cwd=ROOT)
    run = json.loads(raw)
    rows = run["requests"]
    assert run["offered"] == len(rows) == len({r["id"] for r in rows}) == 100
    assert [r["start_us"] for r in rows] == list(range(0, 4_800_000, 48_000))
    assert max(r["start_us"] + r["latency_us"] for r in rows) == run["duration_us"] == 5_000_000

    hist = {k: Counter() for k in ("first", "pace", "total", "gaps")}
    missed_first, missed_pace = set(), set()
    for r in rows:
        assert r["output_tokens"] == 6 and r["status"] == "ok"
        first, total = r["ttft_us"], r["latency_us"]
        assert 0 <= first <= total <= 500_000
        pace = Fraction(total - first, 5)
        hist["first"][first] += 1
        hist["pace"][pace] += 1
        hist["total"][total] += 1
        hist["gaps"][pace] += 5  # The example uses five equal gaps per request.
        if first > 200_000:
            missed_first.add(r["id"])
        if pace > 30_000:
            missed_pace.add(r["id"])

    good = 100 - len(missed_first | missed_pace)
    assert (len(missed_first), len(missed_pace)) == (2, 4)
    assert good == {"A": 96, "B": 94}[name]
    recorded = json.loads((ROOT / "evidence/report.json").read_text(encoding="utf8"))
    assert recorded["synthetic"][name]["good"] == good
    assert Fraction(str(recorded["synthetic"][name]["goodput_rps"])) == Fraction(good, 5)
    tally_file = ROOT / "examples" / f"{name.lower()}.tally.json"
    tally = json.loads(tally_file.read_text(encoding="utf8"))
    buckets = tally["completedByMiss"]
    assert buckets["none"] == good
    assert buckets["ttft"] == len(missed_first - missed_pace)
    assert buckets["tpot"] == len(missed_pace - missed_first)
    assert buckets["ttft+tpot"] == len(missed_first & missed_pace)
    assert sum(buckets.values()) == tally["offered"] == 100
    assert tally["basis"]["cite"] == recorded["report"]["joint"]["cite"]
    print(name, "miss both", sorted(missed_first & missed_pace), "pass", good)
    return hist


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Please run without -O so assertions are enabled")
    a, b = measure("A"), measure("B")
    assert a == b
    print("All four empirical distributions match")
