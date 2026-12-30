"""Pool opponent: picks uniformly among legal actions, with random sizes.

Useful for certification because it reaches odd spots: tiny raises, all-ins,
huge bids.
"""
from toolkit.actions import Action
from toolkit.strategy import Strategy


class RandomLegal(Strategy):
    def decide(self, obs, budget):
        kind = self.rng.choice(sorted(obs.kinds))
        if kind == "raise":
            low, high = obs.raise_min, obs.raise_max
            top = high if self.rng.random() < 0.1 else min(high, low + obs.pot)
            return Action("raise", self.rng.randint(low, top))
        if kind == "bid":
            return Action("bid", self.rng.randint(0, min(obs.my_stack, 2 * obs.pot)))
        if kind == "pass":
            count = {"TriplePass": 3, "DoublePass": 2, "SinglePass": 1}[obs.street]
            return Action("pass", self.rng.sample(range(7), count))
        if kind == "toss":
            return Action("toss", self.rng.randrange(3))
        return self.variant.default_special(obs, kind) if kind in self.variant.special_classes else Action(kind)
