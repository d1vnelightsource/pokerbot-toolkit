"""Write the opponent pool and the held-out bots to fixed files in bots/frozen/.

    python -m tools.freeze --stage prelims [--only regulars,strangers]

Do this when an opponent is added or deliberately made stronger, not when our own bot changes.
Results against the old files are then no longer comparable, so say why in the commit.
"""
import argparse

from arena.games import GAMES
from arena.official import STAGES
from arena.roster import FROZEN, HELD_OUT, POOL, VERSIONS
from tools.bundle import bundle


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", choices=STAGES, default="prelims")
    ap.add_argument("--only")
    args = ap.parse_args()
    everyone = {**POOL, **HELD_OUT}
    names = args.only.split(",") if args.only else everyone
    FROZEN.mkdir(exist_ok=True)
    for name in names:
        path = FROZEN / f"{args.stage}_{name}.py"
        if name == "pot_odds" and args.stage == "prelims":
            path.write_text((VERSIONS / "v02_prelims_pot_odds.py").read_text())     # it was our submission
        else:
            path.write_text(bundle(GAMES[args.stage].variant, everyone[name]))
        print(f"{path.relative_to(FROZEN.parent.parent)}  {path.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
