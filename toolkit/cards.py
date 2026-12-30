"""Cards as bits. A set of cards is one 64-bit number, so joining sets is `|`.

Bit = 13 * suit + rank, with ranks 2..A as 0..12.
"""
import itertools
from functools import lru_cache
from math import comb

import numpy as np

RANKS = "23456789TJQKA"
SUITS = "cdhs"
CARD_BIT = {r + s: 1 << (13 * j + i) for j, s in enumerate(SUITS) for i, r in enumerate(RANKS)}
FULL_DECK = (1 << 52) - 1


def to_mask(cards):
    """['As', 'Kd'] -> mask. Rejects duplicates, which would silently corrupt odds."""
    mask = 0
    for card in cards:
        bit = CARD_BIT[card]
        if mask & bit:
            raise ValueError(f"duplicate card {card}")
        mask |= bit
    return mask


def to_cards(mask):
    return [card for card, bit in CARD_BIT.items() if int(mask) & bit]


def card_bits(mask):
    """The single-card masks inside a set, as an array."""
    mask = int(mask)
    return np.array([1 << i for i in range(52) if mask >> i & 1], dtype=np.int64)


@lru_cache(maxsize=64)
def _choices(n, size):
    flat = itertools.chain.from_iterable(itertools.combinations(range(n), size))
    return np.fromiter(flat, dtype=np.int64, count=comb(n, size) * size).reshape(-1, size)


def all_subsets(mask, size):
    """Every `size`-card subset of a set, as an array of masks."""
    if size == 0:
        return np.zeros(1, dtype=np.int64)
    bits = card_bits(mask)
    if size > len(bits):
        return np.zeros(0, dtype=np.int64)
    return bits[_choices(len(bits), size)].sum(axis=1)
