"""Tables indexed by sets of cards: a running number for every set, and suit-free patterns."""
import itertools
from math import comb

import numpy as np

BINOMIAL = np.array([[comb(c, k) for c in range(52)] for k in range(6)], dtype=np.int64)


def number(cards):
    """A running number for each set of cards, given as card indices in ascending order [..., k]."""
    return sum(BINOMIAL[k + 1].take(cards[..., k]) for k in range(cards.shape[-1]))


def masks(cards):
    """Card indices [..., k] to card sets."""
    return (np.int64(1) << cards.astype(np.int64)).sum(axis=-1)


def cards_of(sets, count):
    """Card indices, in ascending order, of an array of card sets of the same size."""
    found, rest = [], sets
    for _ in range(count):
        low = rest & -rest
        found.append(np.log2(low.astype(np.float64)).astype(np.int64))
        rest = rest ^ low
    return np.stack(found, axis=-1)


def patterns(count):
    """One example of every kind of `count`-card set, treating suits alike, as card sets: the rank
    sets held in the four suits, in descending order."""
    by_size = [np.array([sum(1 << i for i in c) for c in itertools.combinations(range(13), n)], dtype=np.int64)
               for n in range(count + 1)]
    found = []
    for sizes in itertools.product(range(count, -1, -1), repeat=4):
        if sum(sizes) != count or list(sizes) != sorted(sizes, reverse=True):
            continue
        grid = np.stack([g.ravel() for g in np.meshgrid(*(by_size[n] for n in sizes), indexing="ij")])
        same = [(grid[i] >= grid[i + 1]) | (sizes[i] != sizes[i + 1]) for i in range(3)]
        grid = grid[:, same[0] & same[1] & same[2]]
        found.append(grid[0] | grid[1] << 13 | grid[2] << 26 | grid[3] << 39)
    return np.concatenate(found)


def spread(values, count):
    """Values for every set of `count` cards, from those of one example per pattern."""
    examples, table = patterns(count), np.zeros(comb(52, count), dtype=np.float32)
    lanes = [examples >> 13 * s & 0x1FFF for s in range(4)]
    for order in itertools.permutations(range(4)):
        sets = sum(lanes[s] << 13 * place for place, s in enumerate(order))
        table[number(cards_of(sets, count))] = values
    return table
