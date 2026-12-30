"""Speed and accuracy of every odds method on this machine. Takes about half a minute.

    python -m tools.bench_odds
"""
import json
import random
import time

import numpy as np

from toolkit.behaviour import FREE, ActionModel
from toolkit.cards import CARD_BIT, FULL_DECK, to_mask
from toolkit.evaluator import Showdown, evaluate
from toolkit.odds import OddsEngine
from toolkit.ranges import Range
from toolkit.start_data import START_DATA
from toolkit.start_table import StartTable

NAMES = list(CARD_BIT)


def timed(fn, calls):
    """Median and 95th percentile time of one call, in milliseconds."""
    spans = []
    for _ in range(calls):
        started = time.perf_counter()
        out = fn()
        spans.append((time.perf_counter() - started) * 1000)
    return out, round(float(np.median(spans)), 3), round(float(np.quantile(spans, 0.95)), 3)


def coverage(hole, board, final, use_hole=None, spots=25, runs=80):
    """How often the stated 95% interval of a sampled answer contains the exact one."""
    rng, odds, inside = random.Random(7), OddsEngine(Showdown(use_hole), seed=3), 0
    for _ in range(spots):
        cards = rng.sample(NAMES, hole + board)
        mine, shown = to_mask(cards[:hole]), to_mask(cards[hole:])
        live = FULL_DECK & ~(mine | shown)
        hands = np.array([to_mask(rng.sample([c for c in NAMES if c not in cards], hole)) for _ in range(60)])
        weights = np.array([rng.random() ** 3 for _ in hands])
        opp = Range(hands, weights / weights.sum())
        truth = odds.equity(mine, shown, opp, final, max_s=60.0)
        assert truth.method == "exact"
        for _ in range(runs):
            got = odds._sampled(mine, shown, opp, final - board, 0, live, 0.0, 0.0)
            inside += abs(got.value - truth.value) <= got.error
    return round(inside / (spots * runs), 4)


def main():
    rng = random.Random(1)
    rows = []

    def spot(label, hole, board, final, use_hole=None, table=None, max_s=60.0, calls=30, target=0.0):
        odds = OddsEngine(Showdown(use_hole), table, seed=1)
        cards = rng.sample(NAMES, hole + board)
        mine, shown = to_mask(cards[:hole]), to_mask(cards[hole:])
        opp = Range.start(hole, FULL_DECK & ~(mine | shown), rng=odds.rng)
        run = lambda: odds.equity(mine, shown, opp, final, max_s=max_s, target=target)
        run()
        out, median, slow = timed(run, calls)
        rows.append({"case": label, "method": out.method, "median_ms": median, "p95_ms": slow,
                     "error_95": round(out.error, 4), "trials": out.trials})

    hands = (1 << np.random.default_rng(1).random((8192, 52)).argsort(axis=1)[:, :7].astype(np.int64)).sum(axis=1)
    _, ms, _ = timed(lambda: evaluate(hands), 300)
    evaluations = round(8192 / ms * 1000)

    table = StartTable.unpack(START_DATA)
    spot("Hold'em, before the flop", 2, 0, 5, table=table, calls=300)
    spot("Hold'em, river, 990 hands", 2, 5, 5, calls=300)
    spot("Hold'em, turn, 1,035 hands x 46 cards", 2, 4, 5, calls=100)
    spot("Hold'em, flop, 1,081 hands x 1,081 boards", 2, 3, 5, calls=10)
    for limit in (0.001, 0.002, 0.004, 0.010):
        spot(f"Hold'em, flop, {limit * 1000:.0f} ms allowed", 2, 3, 5, max_s=limit, calls=100)
    spot("Hold'em, before the flop without a table, 2 ms allowed", 2, 0, 5, max_s=0.002, calls=100)
    spot("Seven cards each, no board, 2 ms allowed", 7, 0, 0, max_s=0.002, calls=100)
    spot("Omaha, flop, 4 ms allowed", 4, 3, 5, use_hole=2, max_s=0.004, calls=50)

    odds = OddsEngine(seed=1)
    shown = to_mask(["2c", "7h", "9d"])
    opp = Range.start(2, FULL_DECK & ~shown)
    s, strength_ms, _ = timed(lambda: odds.strengths(opp.hands, shown, 5, max_s=1.0), 100)
    _, update_ms, _ = timed(lambda: opp.update(ActionModel().chances(FREE, s)["bet"]), 300)
    gaps = []
    for _ in range(40):
        flop = to_mask(rng.sample(NAMES, 3))
        hands = Range.start(2, FULL_DECK & ~flop).hands
        fine = odds.strengths(hands, flop, 5, runouts=1000, max_s=60.0)
        gaps.append(np.abs(odds.strengths(hands, flop, 5, max_s=60.0) - fine).mean())
    print(json.dumps({"hand_evaluations_per_s": evaluations, "equity": rows,
                      "share_of_95%_intervals_that_hold": {
                          "Hold'em flop": coverage(2, 3, 5), "Hold'em turn": coverage(2, 4, 5),
                          "Three hole cards, flop": coverage(3, 3, 5), "Seven cards each": coverage(7, 0, 0),
                          "Omaha, turn": coverage(4, 4, 5, use_hole=2)},
                      "range_strengths_flop_mean_error": round(float(np.mean(gaps)), 4),
                      "range_strengths_flop_ms": strength_ms, "range_update_ms": update_ms}, indent=1))


if __name__ == "__main__":
    main()
