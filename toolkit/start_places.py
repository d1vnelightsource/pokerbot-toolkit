"""Before the board, for games with more than two private cards: how good is each starting hand?

A few random boards during play would be far too noisy for that. So tools/solve.py works it out
beforehand and stores one byte for every kind of hand. Two hands are of the same kind if they
differ only in their suits: there are 270,725 four-card hands, but just 16,432 kinds.
"""
import base64
import functools
import zlib

import numpy as np

from toolkit.cards import FULL_DECK, all_subsets


def kind_of(hands):
    """A number that is the same for hands that differ only in their suits."""
    a, b, c, d = np.sort(np.stack([hands >> 13 * s & 0x1FFF for s in range(4)]), axis=0)
    return a | b << 13 | c << 26 | d << 39


@functools.lru_cache(maxsize=None)
def all_kinds(hole):
    """Every kind of hand, an example of each, and how many hands it stands for."""
    hands = all_subsets(FULL_DECK, hole)
    kinds, first, count = np.unique(kind_of(hands), return_index=True, return_counts=True)
    return kinds, hands[first], count


class StartPlaces:
    def __init__(self, hole, places):
        self.hole, self._places = hole, places
        self._kinds = all_kinds(hole)[0]

    def places(self, hands):
        """The place of each hand among all starting hands, from 0 (worst) to 1 (best)."""
        return self._places[np.searchsorted(self._kinds, kind_of(hands))]

    @classmethod
    def unpack(cls, stored):
        hole, text = stored
        return cls(hole, np.frombuffer(zlib.decompress(base64.b85decode(text)), dtype=np.uint8) / 255.0)

    @staticmethod
    def pack(hole, places):
        data = np.round(np.asarray(places) * 255).astype(np.uint8).tobytes()
        return hole, base64.b85encode(zlib.compress(data, 9)).decode()


def measure(hole, board_cards, showdown, boards, seed, group=8):
    """The share of other hands that each kind of hand beats: sums over random boards, and counts."""
    rng = np.random.default_rng(seed)
    _, hands, count = all_kinds(hole)
    won, seen = np.zeros(len(hands)), np.zeros(len(hands))
    deck = np.array([1 << i for i in range(52)], dtype=np.int64)
    for _ in range(-(-boards // group)):
        dealt = deck[rng.random((group, 52)).argpartition(board_cards, axis=1)[:, :board_cards]].sum(axis=1)
        # Give every example new suits, or each kind would always meet the same flushes.
        mix, lanes = rng.permutation(4), [hands >> 13 * s & 0x1FFF for s in range(4)]
        turned = sum(lanes[s] << 13 * int(mix[s]) for s in range(4))
        scores = showdown.table(turned, dealt)
        for score, board in zip(scores, dealt):
            fits = (turned & board) == 0
            order = np.argsort(score[fits], kind="stable")
            ranked, weight = score[fits][order], count[fits][order]
            below = np.concatenate([[0], np.cumsum(weight)])
            low, high = (below[np.searchsorted(ranked, score[fits], side)] for side in ("left", "right"))
            won[fits] += (low + high) / 2 / below[-1]
            seen[fits] += 1
    return won, seen


def places_from(hole, won, seen):
    """Turn the shares into places: 0.9 means better than 90% of all starting hands."""
    _, _, count = all_kinds(hole)
    share = won / np.maximum(seen, 1)
    order = np.argsort(share, kind="stable")
    above = np.cumsum(count[order])
    places = np.empty(len(share))
    places[order] = (above - count[order] / 2) / count.sum()
    return places
