"""Which way of choosing a card to throw is best? An example of how to compare rules for a special phase.

    python -m solver.toss_rules          # under a minute

Every rule gets the same deals, and the opponent always throws by the table. The result of a deal is our
chance to win once all private cards are known, so there is little noise: a few thousand deals show
differences that would take thousands of matches.
"""
import argparse
import os
from concurrent.futures import ProcessPoolExecutor
from types import SimpleNamespace

import numpy as np

from toolkit.cards import FULL_DECK, RANKS, SUITS, card_bits
from toolkit.config import LIMITS
from toolkit.evaluator import evaluate
from toolkit.knowledge import knowledge_for
from toolkit.odds import odds_for, spread_runouts
from toolkit.ranges import Range
from variants.toss import Toss, helps

RULES = ("random card", "lowest card", "table", "look ahead", "look ahead, ignoring their throw", "knowing their cards")


def text(cards):
    return tuple(RANKS[c % 13] + SUITS[c // 13] for c in cards)


def deals(job):
    """A row per deal: are we the big blind, and our chance to win with every rule."""
    seed, count = job
    variant, rng, rows = Toss(LIMITS), np.random.default_rng(seed), []
    knowledge, special = knowledge_for(variant, odds_for(variant, seed)), variant.special_play(variant)
    for i in range(count):
        cards = rng.permutation(52)[:8]
        ours, theirs, flop, big_blind = cards[:3], cards[3:6], cards[6:], bool(i % 2)
        thrown = theirs[helps(flop, theirs).argmin()]
        obs = SimpleNamespace(street="toss", hand=text(ours), board=text(flop if big_blind else [*flop, thrown]),
                              opp_cards=(), is_bb=big_blind, hand_num=i, terminal=False)
        knowledge.start(obs)
        held = knowledge.narrow([knowledge.everyone], obs)[0] if big_blind else knowledge.dealt_again(obs)[0]
        evenly = Range(held.hands, np.full(len(held), 1 / len(held)))
        ahead = [special.act(obs, "toss", 0.5, r).value for r in (held, evenly)]
        mine, his, common = (int((1 << c).sum()) for c in (ours, theirs, flop))
        later = spread_runouts(rng, card_bits(FULL_DECK & ~(mine | his | common)), 2, 300)
        me = evaluate(mine | common | 1 << int(thrown) | later)
        chance = []
        for card in ours:
            them = evaluate(his | common | 1 << int(card) | later)
            chance.append(((them < me) + 0.5 * (them == me)).mean())
        chosen = (rng.integers(3), (ours % 13).argmin(), helps(flop, ours).argmin(), *ahead, int(np.argmax(chance)))
        rows.append([big_blind] + [chance[c] for c in chosen])
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--deals", type=int, default=6000)
    a = ap.parse_args()
    cores = os.cpu_count()
    with ProcessPoolExecutor(cores) as pool:
        rows = np.array([r for part in pool.map(deals, [(seed, a.deals // cores) for seed in range(cores)]) for r in part], dtype=float)
    for name, seat in (("both seats", rows[:, 0] >= 0), ("big blind, throws first", rows[:, 0] == 1), ("small blind, sees theirs", rows[:, 0] == 0)):
        print(f"{name} ({seat.sum()} deals)")
        table = rows[seat, 1 + RULES.index("table")]
        for k, rule in enumerate(RULES):
            won = rows[seat, 1 + k]
            print(f"   {rule:34s} wins {won.mean():.1%}   compared with the table {100 * (won - table).mean():+.2f} "
                  f"+-{196 * (won - table).std() / len(won) ** 0.5:.2f} points")


if __name__ == "__main__":
    main()
