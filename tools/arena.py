"""Play a bot against the opponent pool, or everyone against everyone.

    python -m tools.arena                                    our submission against the pool
    python -m tools.arena --bot bots.pot_odds:PotOdds        a strategy that is still in development
    python -m tools.arena --everyone                         full round-robin
    python -m tools.arena --seeds check                      seeds not used while tuning

Held-out opponents can't be used here. That is what makes them worth something: see tools/gate.py.
"""
import argparse
import itertools
import json
import os
import pathlib
import time

from arena.duels import flip, play_all, summary
from arena.official import ROOT, STAGES
from arena.report import cross_table, matchup_table
from arena.roster import POOL, file_for, past_versions
from toolkit.config import LIMITS


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", choices=STAGES, default="prelims")
    ap.add_argument("--bot", default=str(ROOT / "submit" / "bot.py"),
                    help="module:Class, a pool or version name, or a bundled file")
    ap.add_argument("--against", help="comma-separated names; default: the pool and all past versions")
    ap.add_argument("--everyone", action="store_true", help="every pair of bots instead of one bot against all")
    ap.add_argument("--pairs", type=int, default=25, help="pairs of seat-swapped matches per matchup")
    ap.add_argument("--seeds", choices=("tune", "check"), default="tune")
    ap.add_argument("--effort", choices=("FULL", "REDUCED", "MINIMAL"), default="FULL",
                    help="lower is faster; use it for exploring only")
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    ap.add_argument("--hands", type=int, default=LIMITS.hands)
    ap.add_argument("--out", help="also save the numbers as JSON")
    args = ap.parse_args()

    names = args.against.split(",") if args.against else [*POOL, *past_versions(args.stage)]
    files = {n: file_for(args.stage, n) for n in names}
    limit = "" if args.effort == "FULL" else "@" + args.effort
    started = time.time()
    seeds = [f"{args.seeds}-{i}" for i in range(args.pairs)]
    if args.everyone:
        duels = list(itertools.combinations(names, 2))
        jobs = [(f"{files[a]}{limit}", f"{files[b]}{limit}", s) for a, b in duels for s in seeds]
    else:
        me = file_for(args.stage, args.bot)
        label = pathlib.Path(args.bot).name if "/" in args.bot else args.bot
        names = [n for n in names if files[n].read_bytes() != me.read_bytes()]      # not against itself
        duels = [(label, n) for n in names]
        jobs = [(f"{me}{limit}", f"{files[n]}{limit}", s) for n in names for s in seeds]
    pairs = play_all(args.stage, jobs, args.workers, args.hands)
    chunks = {d: pairs[i * args.pairs:(i + 1) * args.pairs] for i, d in enumerate(duels)}

    if args.everyone:
        table = {d: summary(c) for d, c in chunks.items()}
        table |= {(b, a): summary([flip(p) for p in c]) for (a, b), c in chunks.items()}
        print(cross_table(names, table))
    else:
        table = {d: summary(c) for d, c in chunks.items()}
        print(matchup_table(label, {b: s for (_, b), s in table.items()}))
    print(f"\n{len(jobs) * 2:,} matches of {args.hands:,} hands on '{args.seeds}' seeds, {args.effort.lower()} effort, "
          f"{time.time() - started:.0f} s (finished pairs are cached).")
    crash = next((s["crash"] for s in table.values() if s["crash"]), None)
    if crash:
        print("\nA bot crashed outside our wrapper:\n" + crash)
    if args.out:
        path = pathlib.Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"stage": args.stage, "seeds": args.seeds, "pairs": args.pairs,
                                    "hands": args.hands, "effort": args.effort,
                                    "results": {f"{a} v {b}": s for (a, b), s in table.items()}}, indent=1))


if __name__ == "__main__":
    main()
