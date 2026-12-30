"""What the opponent may hold: a list of possible hands, each with a weight.

If there are few enough possible hands they are all listed. Otherwise (Omaha,
Anaconda) a random sample of them stands in for the whole.
Ranges are never changed in place, so an interrupted update can't leave one half done.
"""
from math import comb

import numpy as np

from toolkit.cards import all_subsets, card_bits

# How far to believe our behaviour model about an opponent we know nothing about.
# Of the values tried, 0.5 predicts showdowns best on average over five opponent types
# (tools/measure_updates.py). Against someone who acts at random it does harm, so
# Stage 4 must move it with evidence.
STRANGER_TRUST = 0.5


class Range:
    MAX_LISTED = 20000
    SAMPLE = 4000

    def __init__(self, hands, weights, complete=True):
        self.hands = hands          # int64 card sets, in ascending order
        self.weights = weights      # sums to 1, or empty
        self.complete = complete    # False when `hands` is only a sample

    @classmethod
    def start(cls, count, unseen, known=0, rng=None, sample=SAMPLE, listed=MAX_LISTED):
        """Every `count`-card hand containing the `known` cards, all equally likely. If there are more than
        `listed`, a random sample."""
        missing = count - int(known).bit_count()
        bits = card_bits(int(unseen) & ~int(known))
        if missing < 0 or missing > len(bits):
            raise ValueError("impossible hand size")
        if comb(len(bits), missing) <= listed:
            hands = np.sort(all_subsets(int(unseen) & ~int(known), missing) | int(known))
            return cls(hands, np.full(len(hands), 1.0 / len(hands)))
        return cls.sampled(missing, unseen, known, rng, sample)

    @classmethod
    def sampled(cls, missing, unseen, known=0, rng=None, sample=SAMPLE):
        """`known` plus `missing` random cards. Draws them one by one and drops draws that repeat a card."""
        bits = card_bits(int(unseen) & ~int(known))
        rng, hands = rng or np.random.default_rng(), np.zeros(0, dtype=np.int64)
        while len(hands) < sample:
            drawn = bits[rng.integers(0, len(bits), (2 * sample, missing))]
            cards = np.bitwise_or.reduce(drawn, axis=1)
            hands = np.concatenate([hands, cards[cards == drawn.sum(axis=1)]])
        hands = np.sort(hands[:sample] | int(known))
        return cls(hands, np.full(sample, 1.0 / sample), complete=False)

    def __len__(self):
        return len(self.hands)

    def _keep(self, mask):
        weights = self.weights[mask]
        total = weights.sum()
        if total <= 0:
            return Range(self.hands[:0], self.weights[:0], self.complete)
        return Range(self.hands[mask], weights / total, self.complete)

    def without(self, cards):
        """Drop hands that contain any of these cards (they were seen elsewhere)."""
        hit = (self.hands & int(cards)) != 0
        return self._keep(~hit) if hit.any() else self

    def holding(self, cards):
        """Keep only hands that contain all of these cards (the opponent showed them)."""
        fits = (self.hands & int(cards)) == int(cards)
        return self if fits.all() else self._keep(fits)

    def update(self, likelihood, trust=STRANGER_TRUST):
        """Bayes' rule: weight each hand by how likely the opponent's action was with it.

        `trust` is how far we believe the likelihoods. The rest is spread evenly,
        so one odd play can shrink a hand's weight but never rule it out.
        """
        average = float(likelihood @ self.weights)
        if not np.isfinite(average) or average <= 0:
            return self
        weights = self.weights * (trust * likelihood / average + (1 - trust))
        return Range(self.hands, weights / weights.sum(), self.complete)

    def effective_size(self):
        """How many equally likely hands this range is worth."""
        return float(1.0 / (self.weights @ self.weights)) if len(self) else 0.0
