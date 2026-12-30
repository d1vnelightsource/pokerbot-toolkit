"""How much does reading the opponent's action help, and what does it cost when we misread them?

    python -m tools.measure_updates

Simulates single decisions on every street. The opponent acts according to one of
several personalities, while we always update with our default model. Reports the change
in squared error when predicting the showdown: positive means better than ignoring the
action. The personalities share our model's general shape, so real opponents may be
harder to read than these.
"""
import argparse
import json
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

import numpy as np

from toolkit.behaviour import FACING, FREE, STRANGER, ActionModel
from toolkit.cards import FULL_DECK
from toolkit.odds import OddsEngine
from toolkit.ranges import Range
from toolkit.reader import Seen

def person(bet, bluffs, raises, raise_bluffs, folds):
    """A player with other habits after the first round. `bluffs`: betting rate of weak hands."""
    return ActionModel({**STRANGER, FREE: replace(STRANGER[FREE], often=bet, low=bluffs, high=max(0.8, bet)),
                        FACING: replace(STRANGER[FACING], often=raises, low=raise_bluffs, high=max(0.5, raises),
                                        folds=folds)}, size_tell=0.0)


PEOPLE = {
    "as our model expects": ActionModel(size_tell=0.0),
    "tight": person(0.25, 0.03, 0.05, 0.0, 1.5),
    "bluff-heavy": person(0.55, 0.45, 0.2, 0.15, 1.0),
    "maniac": person(0.85, 0.75, 0.5, 0.45, 0.3),
    "acts at random": person(0.5, 0.499, 0.3, 0.299, 0.8),
}
STREETS = {"flop": 3, "turn": 4, "river": 5}
TRUST = (0.25, 0.5, 0.75, 1.0)


def measure(job):
    name, street, facing, spots, seed = job
    truth, ours = PEOPLE[name], ActionModel()
    rng, odds = np.random.default_rng(seed), OddsEngine(seed=seed)
    errors = []
    while len(errors) < spots:
        cards = 1 << rng.permutation(52)[:9].astype(np.int64)
        mine, theirs, final = (int(cards[a:b].sum()) for a, b in ((0, 2), (2, 4), (4, 9)))
        board = int(cards[4:4 + STREETS[street]].sum())
        opp = Range.start(2, FULL_DECK & ~(mine | board))
        # They judge their own hand well; we estimate with the few runouts used in play.
        theirs_at = int(np.flatnonzero(opp.hands == theirs)[0])
        place = odds.strengths(opp.hands, board, 5, known=mine, runouts=100, max_s=1.0)[theirs_at:theirs_at + 1]
        spot, price = (FACING, 0.38) if facing else (FREE, 0.0)
        chances = truth.chances(spot, place, price)
        kind = rng.choice(list(chances), p=[float(c[0]) for c in chances.values()])
        if kind == "fold":
            continue
        seen = Seen(street, kind, 0, 0.75, price, (), True, spot, False)
        chance = ours.likelihood(seen, odds.strengths(opp.hands, board, 5, known=mine, max_s=1.0))
        won = odds.equity(mine, final, Range(np.array([theirs]), np.ones(1)), 5).value
        errors.append([(odds.equity(mine, board, r, 5, max_s=0.002, target=0.0).value - won) ** 2
                       for r in (opp, *(opp.update(chance, t) for t in TRUST))])
    errors = np.array(errors)
    gain = errors[:, :1] - errors[:, 1:]
    return {"opponent": name, "street": street, "facing_bet": facing,
            "error_ignoring_action": round(float(errors[:, 0].mean()), 4),
            "gain_by_trust": {t: [round(float(g), 4), round(float(e), 4)] for t, g, e in
                              zip(TRUST, gain.mean(0), 1.96 * gain.std(0) / spots ** 0.5)}}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--spots", type=int, default=3000)
    ap.add_argument("--seed", type=int, default=78)
    a = ap.parse_args()
    jobs = [(n, s, f, a.spots, a.seed) for n in PEOPLE for s in STREETS for f in (False, True)]
    with ProcessPoolExecutor(os.cpu_count()) as pool:
        print(json.dumps(list(pool.map(measure, jobs)), indent=1))


if __name__ == "__main__":
    main()
