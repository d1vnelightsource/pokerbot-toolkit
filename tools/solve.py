"""Solve the simplified game with CFR and store the strategy in toolkit/solution_data.py.

    python -m tools.solve --boards 2000 --steps 1000

For a new variant, change the number of cards shown in each round (--shown), of private cards (--hole)
and of private cards that must be used (--use-hole). With three or more private cards, also say where
to store how good each starting hand is (--start). For example, four private cards of which two count:

    python -m tools.solve --hole 4 --use-hole 2 --start variants/omaha_start.py \\
                          --out variants/omaha_solution.py --worth variants/omaha_worth.py

If hands change in another way (exchanges, extra cards), give a function that measures it (--moves):

    python -m tools.solve --moves solver.exchange:measure_moves \\
                          --out variants/anaconda_solution.py --worth variants/anaconda_worth.py

Everything else stays the same. The progress lines show when more steps stop helping.
"""
import argparse
import importlib
import os
import pathlib
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from solver.cfr import Solver
from solver.ladder import ladder_game, measure_moves, menu_from, moves_from
from toolkit.blueprint import Blueprint
from toolkit.config import LIMITS
from toolkit.evaluator import Showdown
from toolkit.start_places import StartPlaces, measure, places_from


def table_name(path, usual):
    """What the table in this file is called: like the file, in capitals. All modules of a bot end up in
    one file, so the tables of two games must not share a name."""
    path = pathlib.Path(path)
    return usual if path.parent.name == "toolkit" else path.stem.upper()


def label(action):
    return action if isinstance(action, str) else "all-in" if action[0] == "all-in" else str(action[1])


def tables(solver, rare):
    """The average strategy of every decision in sixteenths, leaving out situations that come
    up less often than `rare`."""
    rounds = []
    for r, (info, often) in enumerate(zip(solver.rounds, solver.how_often())):
        keep = np.flatnonzero(often >= rare)
        width = max(len(n.actions) for n in info["nodes"])
        table = np.zeros((len(keep), len(info["nodes"]), solver.game.states, width), dtype=np.uint8)
        for node in info["nodes"]:
            table[:, node.id, :, :len(node.actions)] = np.round(solver.average(r, node)[keep] * 15)
        rounds.append({"situations": [info["names"][i] for i in keep], "paths": [n.path for n in info["nodes"]],
                       "menus": [[label(a) for a in n.actions] for n in info["nodes"]], "table": table})
        print(f"round {r + 1}: {len(keep)} of {len(often)} situations kept, covering {often[keep].sum() / often.sum():.2%}")
    return rounds


def worth_curves(solver):
    """Expected share of the pot for each equity (0, 0.05 ... 1) at the end of a betting round,
    by rounds of betting still to come and by whether we act last in them. This is what our main
    strategy uses."""
    rows, rounds, grid = solver.round_values(), len(solver.rounds), np.linspace(0, 1, 21)
    curves = {}
    for r in range(1, rounds):
        for player in (0, 1):                       # the small blind (0) acts last after the first round
            mine = rows[(rows[:, 0] == r) & (rows[:, 1] == player) & (rows[:, 2] >= 3)]
            equity, share, often = mine[:, 3], mine[:, 4], mine[:, 5]
            level, known = np.full(len(grid), np.nan), often.sum() * 1e-3
            for i, e in enumerate(grid):
                near = often * np.exp(-0.5 * ((equity - e) / 0.03) ** 2)
                around = near[np.abs(equity - e) < 0.06].sum()
                if around > known:              # only where such hands really occur
                    level[i] = np.polyfit(equity - e, share, 1, w=np.sqrt(near + 1e-15))[1]
            seen = np.flatnonzero(~np.isnan(level))
            low, high = seen[0], seen[-1]
            # No data at the ends: worthless hands are worth nothing, and the best keep rising.
            level[:low] = np.linspace(0, level[low], low + 1)[:-1]
            slope = (level[high] - level[high - 2]) / 2
            level[high + 1:] = level[high] + slope * np.arange(1, len(grid) - high)
            level = np.interp(grid, grid[~np.isnan(level)], level[~np.isnan(level)])
            curve = np.maximum.accumulate(np.clip(level, 0.0, 3.0))
            curves[rounds - r, player == 0] = [round(float(x), 3) for x in curve]
    return curves


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--shown", default="0,3,4,5", help="board cards in each betting round")
    ap.add_argument("--moves", help="module:function that measures how hands move between rounds, for games "
                                    "without a board: called with (steps, deals, seed), and start_places if there is --start")
    ap.add_argument("--hole", type=int, default=2, help="private cards")
    ap.add_argument("--use-hole", type=int, help="exactly so many private cards must be used at showdown")
    ap.add_argument("--start", help="file for the table of starting hands, if there are three or more private cards")
    ap.add_argument("--start-boards", type=int, default=40000, help="boards dealt to make that table")
    ap.add_argument("--ladder", type=int, default=20, help="strength steps")
    ap.add_argument("--boards", type=int, default=2000)
    ap.add_argument("--steps", type=int, default=1000)
    ap.add_argument("--first", default="1/1/1/all", help="bet sizes in the first round, see solver/ladder.py")
    ap.add_argument("--later", default="0.5,1,2/1/all", help="... and in later rounds")
    ap.add_argument("--rare", type=float, default=2e-5, help="leave out situations less likely than this")
    ap.add_argument("--out", default="toolkit/solution_data.py")
    ap.add_argument("--worth", default="toolkit/worth_data.py")
    a = ap.parse_args()
    started, cores = time.time(), os.cpu_count()
    shown = tuple(int(x) for x in a.shown.split(","))
    showdown, start = Showdown(a.use_hole), None
    note = f'"""Generated by tools/solve.py: {a.boards} boards, {a.steps} steps, ladder of {a.ladder}."""\n'
    with ProcessPoolExecutor(cores) as pool:
        if a.start:
            jobs = [pool.submit(measure, a.hole, shown[-1], showdown, a.start_boards // cores, seed) for seed in range(cores)]
            parts = [places_from(a.hole, *j.result()) for j in jobs]
            sums = [sum(x) for x in zip(*(j.result() for j in jobs))]
            start = StartPlaces.pack(a.hole, places_from(a.hole, *sums))
            pathlib.Path(a.start).write_text(f"{note}{table_name(a.start, 'START_PLACES')} = {start!r}\n")
            # Four independent quarters differ by twice the error of the whole.
            print(f"{a.start}: {len(start[1]) / 1024:.0f} KB, usual error of a starting hand's place "
                  f"{np.std(parts, axis=0, ddof=1).mean() / 2:.2%} ({time.time() - started:.0f} s)", flush=True)
        if a.moves:
            module, name = a.moves.split(":")
            more = {"start_places": start} if start else {}
            jobs = [pool.submit(getattr(importlib.import_module(module), name), a.ladder, 100 * a.boards // cores, seed, **more)
                    for seed in range(cores)]
        else:
            jobs = [pool.submit(measure_moves, shown, a.ladder, a.boards // cores, seed, a.hole, showdown,
                                start_places=start) for seed in range(cores)]
        counts = [j.result() for j in jobs]
    moves = [moves_from(sum(c[i] for c in counts)) for i in range(len(counts[0]))]
    print(f"measured how hands move on {a.boards} boards: {time.time() - started:.0f} s", flush=True)
    solver = Solver(ladder_game(moves, LIMITS.stack, (LIMITS.small_blind, LIMITS.big_blind),
                                menu_from(a.first), menu_from(a.later)))
    while solver.steps < a.steps:
        solver.run(min(a.steps // 5, a.steps - solver.steps))
        print(f"{solver.steps:5d} steps: small blind wins {solver.value():+.2f} chips a hand, a perfect opponent "
              f"would win {solver.exploitability():.2f} ({time.time() - started:.0f} s)", flush=True)
    text = Blueprint.pack(tables(solver, a.rare))
    pathlib.Path(a.out).write_text(f'{note}{table_name(a.out, "SOLUTION")} = "{text}"\n')
    curves = worth_curves(solver)
    lines = ",\n".join(f"    {k}: {v}" for k, v in curves.items())
    pathlib.Path(a.worth).write_text(
        f"{note}# (betting rounds to come, do we act last in them) -> expected share of the pot for\n"
        f"# equities 0, 0.05 ... 1. Above 1 means winning more than the pot holds now.\n"
        f"{table_name(a.worth, 'WORTH')} = {{\n{lines},\n}}\n")
    for k, v in curves.items():
        print(f"{k[0]} rounds to come, {'last' if k[1] else 'first'} to act: " + " ".join(f"{x:.2f}" for x in v[1::2]))
    print(f"{a.out}: {len(text) / 1024:.0f} KB. To use the tables, import them in the variant and set:")
    print(f"    solution, worth = {table_name(a.out, 'SOLUTION')}, {table_name(a.worth, 'WORTH')}")
    if a.start:
        print(f"    start_places = {table_name(a.start, 'START_PLACES')}")


if __name__ == "__main__":
    main()
