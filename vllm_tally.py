"""Export one goodput-tally-v1 per vLLM --save-detailed result line.

Copy this file alone to a Python 3.10+ benchmark host. No network or imports
outside the standard library. The independent reviewer verifies the citation
and numbers. Like any aggregate, these counts can reveal information.

Pass --check-rounding to stop if converting seconds to microseconds would
change any latency flag, even if the same number of requests would pass.
"""

import json
import math
import sys


# Public constants are cross-checked against the pack by test/series.test.mjs.
CONTRACT = {"ttft_us": 200000, "tpot_us": 30000, "e2e_us": 500000, "target_bp": 9500}
BASIS = {
    "query": "identical histograms goodput",
    "objectId": "sha256-974b137a0bf99258e0a2d50b4ffe86764d5f4a852b6e43fd609f94291aa509c2",
    "cite": {
        "version": "knolo-verified-answer-v1",
        "bundleSha256": "sha256-3c649377caf247156314c4345bb828b0f6377785113eec85451dc366f503963c",
        "pack": {
            "byteSha256": "7fa49461fe1081fbde1a421681066c3a334e0906c89529732521841f4332424b",
            "stateRoot": "sha256-95e6fa727ab165ba7cd712d51cd4080620556416bf18efa738643d54dd1ecd79",
        },
    },
}
BUCKETS = (
    "none", "ttft", "tpot", "ttft+tpot", "e2e", "ttft+e2e", "tpot+e2e", "ttft+tpot+e2e"
)
MAX_INT = 2**53 - 1


class RoundingConflict(Exception):
    """Only aggregate counts belong in the diagnostic."""


def check(ok):
    if not ok:
        raise ValueError


def integer(value, low=0, high=MAX_INT):
    check(type(value) is int and low <= value <= high)
    return value


def micros(seconds):
    check(type(seconds) in (int, float) and 0 <= seconds < math.inf)
    # Reproduce JS Math.round for nonnegative binary64, including ties. Adding
    # 0.5 before floor can itself round up to the next integer just below a tie.
    fraction, whole = math.modf(seconds * 1e6)
    return integer(int(whole) + int(fraction >= 0.5))


def seconds_misses(first, last, length):
    # Use the published vLLM comparison order at the pack's three limits.
    # Its per-token quotient is evaluated in binary64 seconds.
    flags = set()
    if first > CONTRACT["ttft_us"] / 1e6:
        flags.add("ttft")
    if length > 1 and (last - first) / (length - 1) > CONTRACT["tpot_us"] / 1e6:
        flags.add("tpot")
    if last > CONTRACT["e2e_us"] / 1e6:
        flags.add("e2e")
    return flags


def tally(data, check_rounding=False):
    offered = integer(data["num_prompts"], 1, 1_000_000_000)
    completed = integer(data["completed"], 0, offered)
    duration = integer(micros(data["duration"]), 1)
    cols = [data[k] for k in ("errors", "ttfts", "latencies", "output_lens")]
    check(all(type(c) is list and len(c) == offered for c in cols))
    bins = dict.fromkeys(BUCKETS, 0)
    errors = tokens = 0
    changed = seconds_only = micros_only = 0
    flips = dict.fromkeys(("ttft", "tpot", "e2e"), 0)
    for err, first_s, last_s, length in zip(*cols):
        check(isinstance(err, str))
        if err:
            errors += 1
            continue
        tokens = integer(tokens + integer(length, 1))
        first, last = micros(first_s), micros(last_s)
        check(first <= last <= duration)
        missed = []
        if first > CONTRACT["ttft_us"]:
            missed.append("ttft")
        if length > 1 and last - first > (length - 1) * CONTRACT["tpot_us"]:
            missed.append("tpot")
        if last > CONTRACT["e2e_us"]:
            missed.append("e2e")
        bins["+".join(missed) or "none"] += 1
        if check_rounding:
            check(first_s <= last_s <= data["duration"])
            raw = seconds_misses(first_s, last_s, length)
            differences = raw.symmetric_difference(missed)
            if differences:
                changed += 1
                seconds_only += int(not raw)
                micros_only += int(not missed)
                for flag in differences:
                    flips[flag] += 1
    check(completed + errors == offered)
    if "failed" in data:
        check(integer(data["failed"]) == errors)
    if changed:
        raise RoundingConflict(
            f"changed rows={changed}, ttft={flips['ttft']}, tpot={flips['tpot']}, "
            f"e2e={flips['e2e']}, timely only in seconds={seconds_only}, "
            f"timely only in microseconds={micros_only}"
        )
    needed = (offered * CONTRACT["target_bp"] + 9999) // 10000
    verdict = "meets" if bins["none"] >= needed else "misses"
    return {
        "version": "goodput-tally-v1",
        "basis": BASIS,
        "contract": CONTRACT,
        "duration_us": duration,
        "offered": offered,
        "completedByMiss": bins,
        "failures": {"error": errors, "timeout": 0, "dropped": 0},
        "decision": {"good": bins["none"], "required": needed, "verdict": verdict},
    }


def reject_constant(_):
    raise ValueError


def unique(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs))
    return result


def main():
    check_rounding = sys.argv[1:] == ["--check-rounding"]
    if len(sys.argv) > 1 and not check_rounding:
        sys.exit("Usage: python3 vllm_tally.py [--check-rounding] < detailed.jsonl > counts.jsonl")
    # Buffer only the public results across runs. A bad final line must never
    # leave a plausible but incomplete set of summaries on standard output.
    output = []
    line = 1
    try:
        for line, raw in enumerate(sys.stdin.buffer, 1):
            value = json.loads(
                raw.decode("utf8"), object_pairs_hook=unique, parse_constant=reject_constant
            )
            result = tally(value, check_rounding)
            del value
            output.append(json.dumps(result, separators=(",", ":")))
        check(output)
    except RoundingConflict as problem:
        print(f"Rounding conflict at line {line}: {problem}. No tallies exported.", file=sys.stderr)
        sys.exit(2)
    except (KeyError, TypeError, ValueError, OverflowError, OSError, RecursionError):
        sys.exit(f"Invalid detailed input at line {line}. No tallies exported.")
    for record in output:
        print(record)


if __name__ == "__main__":
    main()
