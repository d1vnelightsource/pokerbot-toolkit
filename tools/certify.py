"""Play many full matches in the organisers' engine and report every failure.

    python -m tools.certify --stage prelims --bot submit/bot.py --opponent build/random.py \
                            --matches 1000 --workers 4 --seed 1
"""
import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor

from arena.official import STAGES, failures, run_match
from arena.stats import wilson
from toolkit.config import LIMITS


def certify(stage, bot, opponent, matches, workers, seed, hands=LIMITS.hands):
    """Alternates which bot is first, so both seats are covered."""
    def one(i):
        seat = i % 2
        files = (bot, opponent) if seat == 0 else (opponent, bot)
        return seat, run_match(stage, *files, seed=f"{seed}-{i}", hands=hands)

    with ThreadPoolExecutor(workers) as pool:
        played = list(pool.map(one, range(matches)))

    problems, reports, mine = {}, [], []
    for seat, result in played:
        me = result["bots"][seat]
        mine.append(me)
        for name in failures(result, seat):
            problems.setdefault(name, []).append(result["seed"])
        if me["report"]:
            reports.append(me["report"])

    # Repeats of the same action sequence are not new evidence.
    distinct = len({result["actions_id"] for _, result in played})
    wins = sum(b["chips"] > 0 for b in mine)
    bad = len({s for seeds in problems.values() for s in seeds})
    total = lambda key: sum(r[key] for r in reports)
    return {
        "stage": stage, "matches": matches, "distinct_matches": distinct, "hands_each": hands,
        "matches_with_failures": bad,
        "failure_rate_95": [round(x, 5) for x in wilson(min(bad, distinct), distinct)],
        "failures": {k: v[:5] for k, v in problems.items()},
        "wins": wins, "win_rate_95": [round(x, 3) for x in wilson(wins, matches)],
        "slowest_decision_s": round(max(b["slowest_s"] for b in mine), 4),
        "longest_match_s": round(max(b["total_s"] for b in mine), 3),
        "mean_match_s": round(sum(b["total_s"] for b in mine) / matches, 3),
        "reports_found": len(reports),
        **{k: total(k) for k in ("decisions", "ok", "repaired", "fallback", "errors",
                                 "hard_stops", "rested", "wrapper_errors") if reports},
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stage", choices=STAGES, required=True)
    ap.add_argument("--bot", required=True)
    ap.add_argument("--opponent", required=True)
    ap.add_argument("--matches", type=int, default=100)
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    ap.add_argument("--seed", default="1")
    ap.add_argument("--hands", type=int, default=LIMITS.hands)
    a = ap.parse_args()
    out = certify(a.stage, a.bot, a.opponent, a.matches, a.workers, a.seed, a.hands)
    print(json.dumps(out, indent=2))
    raise SystemExit(1 if out["matches_with_failures"] else 0)


if __name__ == "__main__":
    main()
