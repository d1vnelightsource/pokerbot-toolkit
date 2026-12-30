"""How does a typical player act in this game? Fit the opponent model's starting point to a population.

    python -m tools.fit_strangers --stage anaconda --players 40 --out variants/anaconda_people.py

Plays many random personalities (bots/regulars.py) against a few opponents, notes what they do with
which strength of hand, and fits two things per situation: the average over all of them (STRANGER,
what we expect of someone new) and the shape of a single player's curve (PLAYER, what we expect once
we know how loose they are). See toolkit/behaviour.py.

Compare the result with the usual starting point on the whole pool (tools/sweep.py) before using it. In
Anaconda it beat our own earlier version by a lot and still was a step back against other opponents.
"""
import argparse
import os
import pathlib
import time

import numpy as np

from arena import fast
from arena.duels import _pool, fixed_copy
from arena.official import STAGES
from arena.roster import file_for
from toolkit.behaviour import (FACING, FIRST_FACING, FIRST_FREE, FIRST_RAISED, FREE, OPEN, PLAYER, RAISED, STRANGER,
                               Habit, situation)

SPOTS = (OPEN, FIRST_FREE, FIRST_FACING, FIRST_RAISED, FREE, FACING, RAISED)
FOLD, STAY, PUSH = 0, 1, 2


def watch(job):
    """One match: a row per betting decision of the player we study."""
    stage, player, opponent, seed, number = job
    rows, real = [], fast.new_player

    def spy(entry, match_seed):
        made = real(entry, match_seed)
        if str(entry) == player:
            bot, decide = made.strategy, made.strategy.decide
            blind, small = bot.variant.limits.big_blind, bot.variant.limits.small_blind

            def deciding(obs, budget):
                action = decide(obs, budget)
                if obs.street in bot.variant.rounds and min(obs.my_stack, obs.opp_stack) > 0:
                    first = bot.variant.first_round(obs.street)
                    opening = first and not obs.is_bb and obs.my_wager == small and obs.to_call == blind - small
                    spot = OPEN if opening else situation(first, obs.to_call, obs.my_wager > (blind if first else 0))
                    push = action.kind == "raise"
                    size = (action.value - obs.opp_wager) / (obs.pot + obs.to_call) if push else 0.0
                    kind = PUSH if push else FOLD if action.kind == "fold" else STAY
                    rows.append((SPOTS.index(spot), bot.tracker.knowledge.own_place(obs), obs.to_call / obs.pot, kind,
                                 min(size, 3.0), number))
                return action
            made.strategy.decide = deciding
        return made
    fast.new_player = spy
    try:
        fast.play_match(stage, player, opponent, seed)
    finally:
        fast.new_player = real
    return np.array(rows)


def score(chance, happened):
    chance = np.clip(chance, 0.004, 0.996)
    return float(np.where(happened, np.log(chance), np.log(1 - chance)).sum())


def groups(rows, one_by_one):
    if not one_by_one:
        return [rows]
    found = [rows[rows[:, 5] == n] for n in np.unique(rows[:, 5])]
    return [g for g in found if len(g) >= 60]


def fit_push(rows, one_by_one):
    """(score, high, width, bluff share, often) of the best curve for betting and raising."""
    best = (-1e18,)
    for high in (0.5, 0.7, 0.85, 1.0):
        for width in (0.06, 0.12, 0.2, 0.35, 0.5, 0.7):
            for bluffs in (0.03, 0.08, 0.15, 0.25):
                total, last = 0.0, 0.0
                for g in groups(rows, one_by_one):
                    s, y = g[:, 1], g[:, 3] == PUSH
                    often = np.clip(y.mean(), 0.005, 0.95)
                    tries = []
                    for o in np.clip(often * np.array([0.5, 0.7, 0.85, 1.0, 1.2, 1.5]), 0.004, 0.94):
                        low = min(bluffs * o / 0.4, 0.9 * o)
                        tries.append((score(Habit(o, low, max(high, min(1.0, low + 1.05 * (o - low))), width).aggression(s), y), o))
                    value, last = max(tries)
                    total += value
                best = max(best, (total, high, width, bluffs, last))
    return best


def fit_fold(rows, one_by_one):
    """(score, slope, cheap, width) of the best curve for folding."""
    best = (-1e18,)
    prices = rows[:, 2].round(2)
    for width in (0.3, 0.45, 0.6, 0.8, 1.0):
        for cheap in (0.0, 0.1, 0.2, 0.3):
            total, last = 0.0, 0.0
            for g in groups(np.column_stack([rows[:, :2], prices, rows[:, 3:]]), one_by_one):
                tries = []
                for slope in (0.1, 0.3, 0.5, 0.7, 0.9, 1.1, 1.3, 1.6, 2.0, 2.5):
                    chance = np.empty(len(g))
                    for p in np.unique(g[:, 2]):
                        at = g[:, 2] == p
                        chance[at] = Habit(0.1, 0.0, 1.0, 0.3, folds=slope, cheap=cheap, fold_width=width).folding(g[at, 1], p)
                    tries.append((score(chance, g[:, 3] == FOLD), slope))
                value, last = max(tries)
                total += value
            best = max(best, (total, last, cheap, width))
    return best


def fit(job):
    rows, name = job
    push, one = fit_push(rows, False), fit_push(rows, True)
    _, high, width, bluffs, often = push
    sizes = rows[rows[:, 3] == PUSH, 4]
    stranger = {"often": round(often, 3), "low": round(min(bluffs * often / 0.4, 0.9 * often), 3), "high": high, "width": width,
                "size": round(float(np.mean(sizes)), 2) if len(sizes) else 0.85}
    player = {"high": one[1], "width": max(0.1, one[2])}
    asked = rows[(rows[:, 2] > 0) & (rows[:, 3] != PUSH)]
    if len(asked) > 200 and name not in (FIRST_FREE, FREE):
        _, slope, cheap, fold_width = fit_fold(asked, False)
        stranger |= {"folds": slope, "cheap": cheap, "fold_width": fold_width}
        player["fold_width"] = fit_fold(asked, True)[3]
    tidy = lambda found: {k: round(float(v), 3) for k, v in found.items()}
    return name, len(rows), tidy(stranger), tidy(player)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", choices=STAGES, default="prelims")
    ap.add_argument("--players", type=int, default=40)
    ap.add_argument("--against", default="bots.core:Core,maniac,pot_odds")
    ap.add_argument("--out")
    a = ap.parse_args()
    started, names = time.time(), a.against.split(",")
    player = fixed_copy(f"{file_for(a.stage, 'bots.regulars:Regular')}@MINIMAL")
    jobs = [(a.stage, player, fixed_copy(f"{file_for(a.stage, names[i % len(names)])}@MINIMAL"), f"people-{i}", i)
            for i in range(a.players)]
    with _pool(os.cpu_count()) as pool:
        rows = np.concatenate([r for r in pool.map(watch, jobs) if len(r)])
        print(f"{len(rows)} decisions of {a.players} players, {time.time() - started:.0f} s", flush=True)
        by_spot = [(rows[rows[:, 0] == i], name) for i, name in enumerate(SPOTS)]
        fitted = list(pool.map(fit, [j for j in by_spot if len(j[0]) >= 300]))
    lines = {"STRANGER": [], "PLAYER": []}
    for name, count, stranger, shape in fitted:
        print(f"{name:30s}{count:7d} decisions   {stranger}   one player: {shape}")
        lines["STRANGER"].append(f"    {name!r}: Habit({', '.join(f'{k}={v}' for k, v in stranger.items())}),")
        lines["PLAYER"].append(f"    {name!r}: Shape({', '.join(f'{k}={v}' for k, v in shape.items())}),")
    missing = set(SPOTS) - {f[0] for f in fitted}
    print(f"kept from Hold'em for lack of data: {sorted(missing) or 'none'}   ({time.time() - started:.0f} s)")
    if a.out:
        text = '"""Generated by tools/fit_strangers.py: how a typical player acts in this game."""\n'
        text += "from toolkit.behaviour import PLAYER, STRANGER, Habit, Shape\n\n"
        game = pathlib.Path(a.out).stem.upper()         # the tables of two games must not share a name
        for table, usual in (("STRANGER", game), ("PLAYER", f"{game}_SHAPES")):
            text += f"{usual} = {{**{table},\n" + "\n".join(lines[table]) + "\n}\n"
        pathlib.Path(a.out).write_text(text)
        print(f"wrote {a.out}. To use it, import both tables in the variant and set:\n"
              f"    people, shapes = {game}, {game}_SHAPES")


if __name__ == "__main__":
    main()
