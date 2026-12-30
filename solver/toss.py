"""Offline tables for Toss: how much a thrown card helps, and how hands move from round to round.

    python -m solver.toss          # writes variants/toss_data.py, a few seconds

A thrown card still counts for its owner, because it lies on the board. So all that matters is how
much it helps the opponent. `help` is the average place (0 worst, 1 best) that a random opponent's
final hand reaches with this card on the board, for every flop of two cards.
"""
import argparse
import base64
import os
import pathlib
import time
import zlib
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from toolkit.cards import FULL_DECK, all_subsets, card_bits
from toolkit.cardsets import cards_of
from toolkit.evaluator import evaluate
from toolkit.start_matrix import StartMatrix
from toolkit.start_places import all_kinds, places_from

DECK = card_bits(FULL_DECK)


def random_sets(rng, count, size, avoid=0):
    """`count` random sets of `size` cards without those in `avoid`."""
    live = card_bits(FULL_DECK & ~avoid)
    return live[rng.random((count, len(live))).argpartition(size, axis=1)[:, :size]].sum(axis=1)


def measure_help(samples, seed=1):
    """[higher flop card, lower flop card, same suit?, thrown card, its suit]: suit 0 is that of the
    higher flop card, 1 that of the lower one, 2 any other."""
    rng = np.random.default_rng(seed)
    typical = np.sort(evaluate(random_sets(rng, 200_000, 8)))
    table = np.zeros((13, 13, 2, 13, 3))
    for high in range(13):
        for low in range(high + 1):
            for suited in range(2):
                a, b = 1 << high, 1 << low + (0 if suited else 13)
                if a == b:
                    continue
                rest = random_sets(rng, samples, 5, avoid=a | b)        # their three cards, turn and river
                for rank in range(13):
                    for suit, lane in enumerate((0, 0 if suited else 1, 2)):
                        card = 1 << rank + 13 * lane
                        if card & (a | b):
                            continue
                        fits = (rest & card) == 0
                        final = evaluate(rest[fits] | card | a | b)
                        table[high, low, suited, rank, suit] = np.searchsorted(typical, final).mean() / len(typical)
    return table


def measure_chances(boards, seed):
    """Every kind of three-card hand against every other, to the end: wins and number of deals. Both throw
    the card that helps least by the table, and it counts for both."""
    from variants.toss import helps
    rng = np.random.default_rng(seed)
    _, examples, _ = all_kinds(3)
    lanes, n = [examples >> 13 * s & 0x1FFF for s in range(4)], len(examples)
    won, seen = np.zeros((n, n), dtype=np.float32), np.zeros((n, n), dtype=np.float32)
    for _ in range(boards):
        # Give every example new suits, or two kinds would always meet with the same flushes.
        turned = np.zeros(n, dtype=np.int64)
        orders = np.array([rng.permutation(4) for _ in range(24)])[rng.integers(0, 24, n)]
        for s in range(4):
            turned |= lanes[s] << 13 * orders[:, s]
        flop, later = np.split(rng.permutation(52)[:4], [2])
        common = int((1 << flop).sum() + (1 << later).sum())
        fits = np.flatnonzero((turned & common) == 0)
        hands = turned[fits]
        cards = cards_of(hands, 3)
        throw = cards[np.arange(len(cards)), helps(flop, cards).argmin(axis=1)]
        kinds, which = np.unique(throw, return_inverse=True)
        # score[i, j]: hand i with the card that hand j throws.
        score = evaluate(hands[:, None] | common | 1 << kinds[None, :])[:, which]
        apart = (hands[:, None] & hands[None, :]) == 0
        at = np.ix_(fits, fits)
        won[at] += ((score > score.T) + np.float32(0.5) * (score == score.T)) * apart
        seen[at] += apart
    return won, seen


def measure_moves(steps, deals, seed):
    """How strong hands stay strong: steps before the flop, after both throws, on the turn and the river.
    Both players throw the card that helps least by the table. Called by tools/solve.py."""
    from solver.ladder import steps_of
    from toolkit.config import LIMITS
    from toolkit.odds import odds_for
    from variants.toss import Toss, helps
    rng, odds = np.random.default_rng(seed), odds_for(Toss(LIMITS), seed)
    counts = [np.zeros((steps, steps)) for _ in range(3)]
    pairs = np.sort(all_subsets(FULL_DECK, 2))
    for _ in range(deals):
        cards = rng.permutation(52)[:10]
        hands, flop, later = cards[:6].reshape(2, 3), cards[6:8], 1 << cards[8:]
        away = helps(flop, hands).argmin(axis=1)
        thrown = 1 << hands[[0, 1], away]
        three = (1 << hands).sum(axis=1)
        held = three & ~thrown
        board = int((1 << flop).sum() | thrown[0] | thrown[1])
        before = steps_of(odds.strengths(three, 0, 5), steps)
        for r, card in enumerate((0, *later)):
            board |= int(card)
            crowd = pairs[(pairs & board) == 0]
            now = steps_of(odds.strengths(crowd, board, 6, runouts=32, max_s=60.0)[np.searchsorted(crowd, held)], steps)
            np.add.at(counts[r], (before, now), 1.0)
            before = now
    return counts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--samples", type=int, default=20000)
    ap.add_argument("--out", default="variants/toss_data.py")
    ap.add_argument("--chances", help="also work out the chances between starting hands and store them here")
    ap.add_argument("--boards", type=int, default=8000)
    ap.add_argument("--reuse", action="store_true", help="use the deals of the last run again")
    ap.add_argument("--numbers", type=int, default=24, help="numbers stored per hand, see toolkit/start_matrix.py")
    a = ap.parse_args()
    table = measure_help(a.samples)
    data = np.round(table * 65535).astype("<u2").tobytes()
    text = base64.b85encode(zlib.compress(data, 9)).decode()
    pathlib.Path(a.out).write_text(f'"""Generated by solver/toss.py: how much a thrown card helps, for every flop."""\nTOSS_HELP = "{text}"\n')
    print(f"{a.out}: {len(text) / 1024:.0f} KB")
    if a.chances:
        cores, started, counts = os.cpu_count(), time.time(), pathlib.Path("build/toss_counts.npz")
        if a.reuse:
            parts = list(np.load(counts)["parts"])
        else:
            with ProcessPoolExecutor(cores) as pool:
                parts = [np.stack(j.result()) for j in [pool.submit(measure_chances, a.boards // cores, seed) for seed in range(cores)]]
            np.savez_compressed(counts, parts=np.array(parts, dtype=np.float32))
        won, seen = (sum(p[k] for p in parts) for k in (0, 1))
        half = [(sum(p[0] for p in some), sum(p[1] for p in some)) for some in (parts[::2], parts[1::2])]
        print(f"{a.boards} boards dealt ({time.time() - started:.0f} s)", flush=True)
        # How many numbers per hand? Fit on one half of the deals, check on the other.
        for numbers in (8, 16, 24, 32, 48):
            left, right = StartMatrix.fit(3, 5, half[0][0] / np.maximum(half[0][1], 1), half[0][1], numbers)
            w, n = half[1]
            error = ((0.5 + left @ right.T - w / np.maximum(n, 1)) ** 2 * n).sum() / n.sum()
            print(f"  {numbers:2d} numbers per hand: squared error against new deals {1e4 * error:.3f} e-4")
        left, right = StartMatrix.fit(3, 5, won / np.maximum(seen, 1), seen, a.numbers)
        # How good is a hand among all? Every opponent counts as often as he can really hold his cards.
        count = all_kinds(3)[2].astype(np.float32)
        stored = StartMatrix.pack(3, 5, left, right, places_from(3, won @ count, seen @ count))
        pathlib.Path(a.chances).write_text(f'"""Generated by solver/toss.py: {a.boards} boards."""\nTOSS_CHANCES = {stored!r}\n')
        print(f"{a.chances}: {len(repr(stored)) / 1024:.0f} KB ({time.time() - started:.0f} s)")
    names = "23456789TJQKA"
    for high, low, suited in ((12, 7, 0), (5, 4, 1), (9, 9, 0)):
        row = table[high, low, suited]
        print(f"flop {names[high]}{names[low]}{' suited' if suited else ''}: "
              + " ".join(f"{names[r]}{row[r, 2]:.3f}" for r in range(13)) + f"   same suit as the first: {row[2, 0]:.3f}")


if __name__ == "__main__":
    main()
