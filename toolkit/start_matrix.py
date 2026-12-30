"""Before the board, for games with three private cards: stored chances between all kinds of hands.

There are 1,755 kinds of three-card hands (suits aside), so three million pairings. Stored as they are
they would be far too big. But a chance is mostly a matter of a few properties of each hand, so a few
numbers per hand reproduce them: the chance of hand i against hand j is 0.5 + left[i] @ right[j].
Because my chance is one minus yours, `right` is just another mixture of the same numbers: left @ mix.
Made by the solver module of the game, because it depends on what happens later in the hand.
"""
import base64
import zlib

import numpy as np

from toolkit.start_places import all_kinds, kind_of


class StartMatrix:
    ERROR = 0.01

    def __init__(self, hole, board, left, right, place):
        self.HOLE, self.BOARD, self.left, self.right, self.place = hole, board, left, right, place
        self._kinds = all_kinds(hole)[0]

    def kind(self, hands):
        return np.searchsorted(self._kinds, kind_of(hands))

    @classmethod
    def unpack(cls, stored):
        hole, board, mix, *texts = stored
        mix = np.array(mix)
        numbers, place = (np.frombuffer(zlib.decompress(base64.b85decode(t)), dtype=np.int8) for t in texts)
        left = numbers.reshape(-1, len(mix)) / 127.0
        return cls(hole, board, left, left @ mix, (place.astype(int) + 128) / 255.0)

    @staticmethod
    def pack(hole, board, left, right, place):
        """One byte per number, and a small matrix for the mixture. `place`: how good each kind of hand is
        among all hands, from 0 to 1."""
        size = np.abs(left).max(axis=0)
        data = np.round(left / size * 127).astype(np.int8)
        inverse = np.linalg.pinv(data / 127.0)
        mix = inverse @ (right @ left.T) @ inverse.T
        squeeze = lambda numbers: base64.b85encode(zlib.compress(numbers.astype(np.int8).tobytes(), 9)).decode()
        return (hole, board, [[round(float(x), 5) for x in row] for row in mix], squeeze(data),
                squeeze(np.round(np.asarray(place) * 255) - 128))

    @classmethod
    def fit(cls, hole, board, chances, seen, numbers=12):
        """The best few numbers per hand for a measured matrix of chances. Pairings that were never dealt
        are filled in by the fit itself."""
        off = np.where(seen > 0, chances - 0.5, 0.0)
        off = (off - off.T) / 2                             # my chance is one minus yours
        known, found = seen > 0, off
        guess = np.random.default_rng(1).standard_normal((len(off), numbers + 8))
        for _ in range(6):                                  # a few rounds find the leading parts well enough
            basis, _ = np.linalg.qr(found @ (found.T @ guess))
            u, s, v = np.linalg.svd(basis.T @ found, full_matrices=False)
            guess, u = basis @ u, basis @ u[:, :numbers]
            left, right = u * np.sqrt(s[:numbers]), v[:numbers].T * np.sqrt(s[:numbers])
            found = np.where(known, off, left @ right.T)
        return left, right

    def lookup(self, mine, opp):
        """My chance against a range of hands."""
        return float(self.against_each(mine, opp.hands) @ opp.weights)

    def against_each(self, mine, hands):
        """My chance against each single hand."""
        me = self.left[self.kind(np.array([int(mine)], dtype=np.int64))[0]]
        return (0.5 + self.right[self.kind(hands)] @ me).clip(0.02, 0.98)

    def places(self, hands):
        return self.place[self.kind(hands)]
