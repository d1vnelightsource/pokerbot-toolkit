"""Hand strength for whole arrays of hands at once, for any number of cards from 5 up.

A score is `category << 26 | tie-break`; higher wins and equal means a split.
Tie-breaks are 13-bit rank sets, which compare correctly as plain numbers.
"""
import itertools
from math import comb

import numpy as np

HIGH, PAIR, TWO_PAIR, TRIPS, STRAIGHT, FLUSH, FULL_HOUSE, QUADS, STRAIGHT_FLUSH = range(9)
_CAT = 26
_LANE = 0x1FFF


def _build_tables():
    sets = np.arange(8192, dtype=np.int64)
    count = sum((sets >> i) & 1 for i in range(13))

    top = [np.zeros(8192, dtype=np.int64)]      # top[k][s] = the k highest ranks of s
    for _ in range(5):
        rest = sets ^ top[-1]
        highest = np.zeros(8192, dtype=np.int64)
        for i in range(13):
            highest = np.where(rest >> i & 1, 1 << i, highest)
        top.append(top[-1] | highest)

    straight = np.zeros(8192, dtype=np.int64)
    runs = [0b1000000001111] + [0b11111 << i for i in range(9)]     # A-5 first, A-high last
    for i, run in enumerate(runs):
        straight[(sets & run) == run] = i + 1

    straight_score = np.where(straight, STRAIGHT << _CAT | straight, 0)
    flush_score = np.where(count >= 5, FLUSH << _CAT | top[5], 0)
    flush_score = np.where(straight, STRAIGHT_FLUSH << _CAT | straight, flush_score)

    # High card, one pair and two pair in one go, indexed by the set of paired ranks:
    # `base` holds the category and pairs, `strip` removes them from the rank set
    # and picks which kicker table to use (5, 3 or 1 kickers).
    kinds = np.minimum(count, 2)
    base = np.choose(kinds, [0, PAIR << _CAT, TWO_PAIR << _CAT]) | top[2] << 13
    strip = top[2] | kinds << 13
    kick = np.concatenate([top[5], top[3], top[1]])
    return top[1], top[2], straight_score, flush_score, base, strip, kick


_TOP1, _TOP2, _STRAIGHT, _FLUSH, _BASE, _STRIP, _KICK = _build_tables()
_COUNT = np.array([i.bit_count() for i in range(8192)])
_RANK = np.array([max(0, i.bit_length() - 1) for i in range(8192)])     # the highest rank in a set
_PAIRS_OF_RANKS = [(high, low) for high in range(13) for low in range(high + 1)]
_TWO_CARD_GROUP = np.array([high * (high + 1) // 2 + min(low, high) for high in range(13) for low in range(13)])
_TWO_CARDS = np.array([[1 << high | 1 << low for high, low in _PAIRS_OF_RANKS],
                       [1 << high if high == low else 0 for high, low in _PAIRS_OF_RANKS], [0] * 91, [0] * 91])


def _lanes(cards):
    """The ranks held in each suit."""
    return cards & _LANE, cards >> 13 & _LANE, cards >> 26 & _LANE, cards >> 39


def _held(lanes):
    """Ranks held at least once, twice, three times and four times."""
    a, b, c, d = lanes
    ab, cd, a_or_b, c_or_d = a & b, c & d, a | b, c | d
    return a_or_b | c_or_d, ab | cd | (a_or_b & c_or_d), (ab & c_or_d) | (cd & a_or_b), ab & cd


def evaluate(hands):
    """Scores for an int64 array of card sets (any shape). Best five cards count."""
    lanes = _lanes(hands)
    score = _without_flush(*_held(lanes))
    for suit in lanes:
        np.maximum(score, _FLUSH.take(suit), out=score)
    return score


def _without_flush(ranks, pairs, trips, quads):
    """Scores from how often each rank is held, ignoring suits."""
    score = _BASE.take(pairs)
    score += _KICK.take(ranks ^ _STRIP.take(pairs))
    np.maximum(score, _STRAIGHT.take(ranks), out=score)

    # Three or more of a kind: only about 1 hand in 13, so handled separately.
    at = np.flatnonzero(trips)
    if at.size:
        flat = score.ravel()
        r, p, t = ranks.ravel()[at], pairs.ravel()[at], trips.ravel()[at]
        q = quads.ravel()[at]
        best = _TOP1[t]
        other = p ^ best
        value = np.where(other, FULL_HOUSE << _CAT | best << 13 | _TOP1[other],
                         TRIPS << _CAT | best << 13 | _TOP2[r ^ best])
        four = _TOP1[q]
        value = np.where(q, QUADS << _CAT | four << 13 | _TOP1[r ^ four], value)
        flat[at] = np.maximum(flat[at], value)
        score = flat.reshape(score.shape)
    return score


def _by_ranks(held, size):
    """Groups hands of `size` cards that hold the same ranks: (what each group holds, in the form
    of _held, and the group of each hand)."""
    if size == 2:
        ranks = held[0]
        return _TWO_CARDS, _TWO_CARD_GROUP.take(_RANK.take(ranks) * 13 + _RANK.take(ranks & -ranks))
    kinds = np.stack(held)
    key = ((kinds[0] << 13 | kinds[1]) << 13 | kinds[2]) << 13 | kinds[3]
    _, first, group = np.unique(key, return_index=True, return_inverse=True)
    return kinds[:, first], group


def evaluate_all(hands, boards):
    """Scores of every hand on every board, [board, hand]: the same as evaluating each pair, but
    several times as fast. All hands must have the same number of cards.

    Without a flush, only the ranks count, and 1,081 two-card hands have just 91 different sets of
    ranks. So each set is scored once per board, and flushes are added where a board allows them.
    Cards that are both in a hand and on the board are not noticed: ignore the score of such pairs.
    """
    if len(boards) < 4:
        return evaluate(hands[None, :] | boards[:, None])       # not worth the trouble
    size = int(hands[0]).bit_count()
    hand_lanes, board_lanes = _lanes(hands), _lanes(boards)
    groups, group = _by_ranks(_held(hand_lanes), size)
    if 3 * groups.shape[1] > len(hands):
        return evaluate(hands[None, :] | boards[:, None])
    r, p, t, q = groups[:, None, :]
    br, bp, bt, bq = (x[:, None] for x in _held(board_lanes))
    score = _without_flush(br | r, bp | p | (br & r), bt | t | (bp & r) | (br & p),
                           bq | q | (bt & r) | (bp & p) | (br & t)).take(group, axis=1)
    for hand_suit, board_suit in zip(hand_lanes, board_lanes):
        for at in np.flatnonzero(_COUNT.take(board_suit) + size >= 5):
            np.maximum(score[at], _FLUSH.take(hand_suit | board_suit[at]), out=score[at])
    return score


class Showdown:
    """How hole and board cards combine.

    Default: best five of everything. `use_hole=2` means exactly two hole cards
    must be used, as in Omaha.
    """

    def __init__(self, use_hole=None):
        self.use_hole = use_hole
        self._hands = self._parts = self._which = None      # the last hands scored, taken apart

    def work(self, hole_cards, board_cards):
        """How much more work one comparison is than in a game where simply the best five count."""
        k = self.use_hole
        return 1 if k is None else comb(hole_cards, k) * comb(board_cards, 5 - k)

    def hole_parts(self, hands):
        """(n,) card sets -> (n, p) usable parts of each hand."""
        if self.use_hole is None:
            return hands[:, None]
        return _parts(hands, self.use_hole)

    def board_parts(self, boards):
        if self.use_hole is None:
            return boards[:, None]
        return _parts(boards, 5 - self.use_hole)

    def table(self, hands, boards):
        """The best score of every hand on every board, [board, hand]."""
        if self.use_hole is None:
            return evaluate_all(hands, boards)
        # Thousands of hands share the same few parts (1,326 pairs of cards, for example). So score
        # every part once per board, and let each hand look up its own.
        if hands is not self._hands:
            theirs = self.hole_parts(hands)
            self._parts, which = np.unique(theirs, return_inverse=True)
            self._hands, self._which = hands, which.reshape(theirs.shape)
        on_board = self.board_parts(boards)
        scores = evaluate_all(self._parts, on_board.ravel())
        best = scores.reshape(*on_board.shape, len(self._parts)).max(axis=1)
        return best[:, self._which].max(axis=2)

    @staticmethod
    def score(hole, board):
        """Best score over all part pairs. `hole` and `board` broadcast except the last axis."""
        if hole.shape[-1] == 1 and board.shape[-1] == 1:
            return evaluate(hole[..., 0] | board[..., 0])
        return evaluate(hole[..., :, None] | board[..., None, :]).max(axis=(-1, -2))


def _parts(sets, size):
    """All `size`-card subsets of each set. Every set must have the same number of cards."""
    held, rest = [], sets
    for _ in range(int(sets[0]).bit_count()):
        held.append(rest & -rest)       # peel off the lowest card
        rest = rest ^ held[-1]
    held = np.stack(held, axis=1)
    choice = list(itertools.combinations(range(held.shape[1]), size))
    return held[:, choice].sum(axis=2)
