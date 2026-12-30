"""One quick match with everything visible: errors in full, a few hands move by move, time per move.

    python -m tools.tryout --stage anaconda --bot bots.core:Core --against tight --hands 200 --show 3

The first thing to run after any change. The arena's wrapper turns an error into a legal move, so
without this a broken strategy just looks weak.
"""
import argparse
import collections
import re
import traceback

from arena import fast
from arena.official import STAGES
from arena.roster import file_for


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", choices=STAGES, default="prelims")
    ap.add_argument("--bot", required=True)
    ap.add_argument("--against", default="random")
    ap.add_argument("--hands", type=int, default=200)
    ap.add_argument("--seed", default="tryout")
    ap.add_argument("--effort", choices=("FULL", "REDUCED", "MINIMAL", "SIMPLE"), default="FULL")
    ap.add_argument("--show", type=int, default=2, help="hands to print")
    a = ap.parse_args()
    ours, theirs = f"{file_for(a.stage, a.bot)}@{a.effort}", file_for(a.stage, a.against)
    errors, real = collections.Counter(), fast.new_player

    def watched(entry, seed):
        player = real(entry, seed)
        name = "ours" if str(entry) == ours else "theirs"

        def note(counter, exc, usual=player._error):
            lines = traceback.format_exception(exc)
            errors[name, "".join(lines[-4:])] += 1
            return usual(counter, exc)
        player._error = note
        return player
    fast.new_player = watched
    try:
        match = fast.play_match(a.stage, ours, theirs, a.seed, a.hands, keep_log=True)
    finally:
        fast.new_player = real
    for name, bot in zip(("ours", "theirs"), match["bots"]):
        print(f"{name:7s}{bot['chips'] / a.hands:+9.1f} chips a hand, {1000 * bot['seconds'] / max(1, bot['decisions']):.2f} ms a move, "
              f"slowest {1000 * bot['slowest']:.0f} ms, {bot['seconds'] * 1000 / a.hands:.1f} s per 1000 hands; "
              + ", ".join(f"{k} {bot[k]}" for k in ("decisions", "repaired", "fallback", "errors", "problems")))
    for (name, text), times in errors.most_common(5):
        print(f"\n--- {times} times, {name}:\n{text}")
    starts = [i for i, line in enumerate(match["log"]) if re.match(r"Round #\d+", line)] + [len(match["log"])]
    for i in range(min(a.show, len(starts) - 1)):
        print("\n" + "\n".join(match["log"][starts[i]:starts[i + 1]]).replace("BOT_A", "WE").replace("BOT_B", "THEY"))


if __name__ == "__main__":
    main()
