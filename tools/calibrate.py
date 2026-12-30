"""How fast is this machine compared with the one we develop on? Takes a few seconds.

    python -m tools.calibrate

Send the printed block back. It holds speeds and versions only.
"""
import json
import platform
import sys
import time

from toolkit.config import LIMITS
from toolkit.guard import HardTimeout, HardTimer

# Measured on the development container (4-core Xeon 2.3 GHz, Python 3.12, idle).
DEVELOPMENT = {"python_loops_per_s": 27_000_000, "evaluations_per_s": 3_040_000}


def best_rate(fn, n, repeats=7):
    """Fastest of several runs, which is the least disturbed by other programs."""
    best = float("inf")
    for _ in range(repeats):
        started = time.perf_counter()
        fn(n)
        best = min(best, time.perf_counter() - started)
    return n / best


def python_loop(n):
    total = 0
    for i in range(n):
        total += (i * 7) % 13
    return total


def evaluations(n):
    import eval7
    cards = [eval7.Card(c) for c in ("As", "Kd", "7h", "8h", "2c", "Jd", "Ts")]
    evaluate = eval7.evaluate
    for _ in range(n):
        evaluate(cards)


def timer_lateness(rounds=50):
    """Worst delay between asking for a hard stop and getting it, in milliseconds."""
    timer, worst = HardTimer(), 0.0
    if not timer.available:
        return None
    for _ in range(rounds):
        started = time.perf_counter()
        try:
            timer.call(python_loop, (10**9,), 0.01)
        except HardTimeout:
            worst = max(worst, time.perf_counter() - started - 0.01)
    return round(worst * 1000, 3)


def main():
    result = {
        "system": platform.system(),
        "python": platform.python_version(),
        "hard_timer": HardTimer().available,
        "timer_late_ms": timer_lateness(),
        "python_loops_per_s": round(best_rate(python_loop, 1_000_000)),
    }
    try:
        result["evaluations_per_s"] = round(best_rate(evaluations, 300_000))
    except ImportError:
        result["evaluations_per_s"] = "eval7 is not installed"
    for key in ("python_loops_per_s", "evaluations_per_s"):
        ours = DEVELOPMENT[key]
        if ours and isinstance(result[key], (int, float)):
            result[key.replace("_per_s", "_vs_development")] = round(result[key] / ours, 2)
    print(json.dumps(result, indent=2))
    if sys.version_info[:2] != (3, 12):
        print("Note: we develop on Python 3.12.")
    if not result["hard_timer"]:
        print("Note: no hard timer here (normal on Windows). Only deadline checks protect against hangs.")
    print(f"Time target per match: {LIMITS.target_s} s of the {LIMITS.bank_s:.0f} s allowed.")


if __name__ == "__main__":
    main()
