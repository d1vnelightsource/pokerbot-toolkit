"""Compare settings of a strategy on the same deals against the same opponents.

    python -m tools.sweep --bot bots.core:Core --try "TRUST=0.4" --try "TRUST=0.8"
    python -m tools.sweep --stage anaconda --hands 500 --bot bots.core:Core --try "TUNING=Tuning(faith=0.5); EXPERT=False"

Each --try changes class attributes, of the strategy or of a named class. The first row is
the bot as it is; the others show the difference from it, measured on identical deals and with
the luck of the deal removed (arena/luck.py). Trying many settings always turns up a lucky one,
so confirm the winner with --seeds check before believing it, and let tools/gate.py decide.
"""
import argparse
import hashlib
import os
import pathlib
import re

from arena.duels import play_all, summary
from arena.games import GAMES
from arena.official import ROOT, STAGES
from arena.roster import file_for
from arena.stats import mean_interval
from toolkit.config import LIMITS

# A narrow panel is a trap: a change that beat our own previous version and three others was clearly
# worse against a held-out bot. So by default the whole pool, and the current upload ("current").
PANEL = "current,tight,deceiver,adaptive,bluff_heavy,regulars,pot_odds,bots.blueprint_bot:BlueprintBot"


def variant_file(stage, bot, change):
    """The bot's file with class attributes overridden, just before the entry point."""
    base = file_for(stage, bot).read_text()
    cls = bot.split(":")[1]
    # "TRUST=0.8" belongs to the strategy; "OpponentModel.MEMORY=500" is taken as it stands.
    parts = [part.strip() for part in change.split(";") if part.strip()]
    # LIMITS can't be assigned to normally, because nothing should change it during a match.
    parts = [re.sub(r"^LIMITS\.(\w+)\s*=(.*)$", r"object.__setattr__(LIMITS, '\1', \2)", p) for p in parts]
    lines = "\n".join(p if re.match(r"[A-Z]\w*\.|object", p) else f"{cls}.{p}" for p in parts)
    marker = "\n# --- entry point"
    if base.count(marker) != 1:
        raise SystemExit("this bot has no entry point marker")
    name = re.sub(r"[^A-Za-z0-9.]+", "_", f"{cls}_{change}")[:60] + "_" + hashlib.sha256(change.encode()).hexdigest()[:8]
    path = ROOT / "build" / "sweep" / f"{stage}_{name}.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(base.replace(marker, f"\n{lines}\n{marker}"))
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", choices=STAGES, default="prelims")
    ap.add_argument("--bot", required=True)
    ap.add_argument("--try", dest="changes", action="append", default=[])
    ap.add_argument("--against", default=PANEL)
    ap.add_argument("--pairs", type=int, default=8)
    ap.add_argument("--seeds", choices=("tune", "check"), default="tune")
    ap.add_argument("--hands", type=int, default=LIMITS.hands, help="shorter matches give answers sooner")
    ap.add_argument("--effort", choices=("FULL", "REDUCED", "MINIMAL"), default="MINIMAL")
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    args = ap.parse_args()

    limit = "" if args.effort == "FULL" else "@" + args.effort
    names = args.against.split(",")
    files = {"as it is": file_for(args.stage, args.bot)}
    files |= {c: variant_file(args.stage, args.bot, c) for c in args.changes}
    seeds = [f"{args.seeds}-{i}" for i in range(args.pairs)]
    opponent = lambda name: GAMES[args.stage].upload if name == "current" else file_for(args.stage, name)
    jobs = [(f"{f}{limit}", f"{pathlib.Path(opponent(n))}{limit}", s)
            for f in files.values() for n in names for s in seeds]
    pairs = play_all(args.stage, jobs, args.workers, args.hands)
    size = len(seeds)
    table = {(v, n): pairs[(i * len(names) + j) * size:(i * len(names) + j + 1) * size]
             for i, v in enumerate(files) for j, n in enumerate(names)}

    print(f"{'':44s}" + "".join(f"{n.split(':')[-1]:>30s}" for n in names) + f"{'average':>16s}")
    for v in files:
        cells, wins, gains = "", [], []
        for n in names:
            s = summary(table[v, n])
            wins.append(s["win_rate"][0])
            if v == "as it is":
                mean, low, high = s["fair_chips_per_hand"]
                gains.append(mean)
                cells += f"{s['win_rate'][0]:9.0%} {mean:+8.1f} [{low:+4.0f},{high:+4.0f}]  "
            else:
                gap = mean_interval([x["fair_per_hand"] - y["fair_per_hand"]
                                     for x, y in zip(table[v, n], table["as it is", n])])
                gains.append(gap[0])
                cells += f"{s['win_rate'][0]:9.0%} {gap[0]:+8.1f} ±{gap[2] - gap[0]:5.1f}      "
        print(f"{v[:43]:44s}{cells}{sum(wins) / len(wins):6.1%} {sum(gains) / len(gains):+8.1f}")
    print(f"\n{size} pairs of {args.hands}-hand matches each, '{args.seeds}' seeds, {args.effort.lower()} effort. "
          "First row: win rate, and chips per hand with the luck of the deal removed [95% interval]. "
          "Other rows: win rate, and the same chips compared with the first row.")


if __name__ == "__main__":
    main()
