"""Before the board: stored equity between all 169 kinds of two-card hands.

Built offline by tools/make_start_table.py. Suits are averaged out, which is
right as long as the range treats all suits alike, as it does before the board.
"""
import base64
import zlib

import numpy as np

from toolkit.cards import FULL_DECK, all_subsets

KINDS = 169
HIGHEST_RANK = np.array([max(0, i.bit_length() - 1) for i in range(8192)], dtype=np.int64)


def hand_kind(hands):
    """Two-card sets -> 0..168: suited above the diagonal, pairs on it, offsuit below."""
    lanes = [(hands >> 13 * s) & 0x1FFF for s in range(4)]
    ranks = lanes[0] | lanes[1] | lanes[2] | lanes[3]
    low = HIGHEST_RANK[ranks & -ranks]
    high = HIGHEST_RANK[ranks]
    suited = (lanes[0] == ranks) | (lanes[1] == ranks) | (lanes[2] == ranks) | (lanes[3] == ranks)
    return np.where(suited, high * 13 + low, low * 13 + high)


class StartTable:
    HOLE, BOARD = 2, 5
    ERROR = 0.001       # 95% bound; 100 random matchups against exact: rms 0.0003, worst 0.0008

    def __init__(self, equity):
        self.equity = equity                    # [mine, theirs]
        hands = all_subsets(FULL_DECK, 2)
        kinds = hand_kind(hands)
        self._kind = dict(zip(hands.tolist(), kinds.tolist()))
        combos = np.bincount(kinds, minlength=KINDS)
        # Strength of each kind: its place among all hands, from 0 (worst) to 1 (best).
        against_all = equity @ combos / combos.sum()
        order = np.argsort(against_all)
        above = np.cumsum(combos[order])
        self.place = np.empty(KINDS)
        self.place[order] = (above - combos[order] / 2) / combos.sum()

    @classmethod
    def unpack(cls, text):
        upper = np.frombuffer(zlib.decompress(base64.b64decode(text)), dtype="<u2") / 65535.0
        equity = np.full((KINDS, KINDS), 0.5)
        i, j = np.triu_indices(KINDS, 1)
        equity[i, j] = upper
        equity[j, i] = 1.0 - upper
        return cls(equity)

    @staticmethod
    def pack(equity):
        upper = equity[np.triu_indices(KINDS, 1)]
        data = np.round(upper * 65535).astype("<u2").tobytes()
        return base64.b64encode(zlib.compress(data, 9)).decode()

    def lookup(self, mine, opp):
        """My equity against a range of two-card hands."""
        return float(self.equity[self._kind[int(mine)]][hand_kind(opp.hands)] @ opp.weights)

    def against_each(self, mine, hands):
        """My equity against each single hand."""
        return self.equity[self._kind[int(mine)]][hand_kind(hands)]

    def places(self, hands):
        return self.place[hand_kind(hands)]
