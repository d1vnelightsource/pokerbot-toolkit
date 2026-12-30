"""Learns the habits of the player we face, starting from a typical stranger.

For each kind of situation it counts how often they bet or raise, how often they fold for
the price, and, at showdowns, how often their bets turned out to be weak. The better we know
them, the sharper their curves become (see behaviour.py). Three brakes keep a deceptive
opponent from leading us astray:
  * the stranger counts as a number of observations, so a few hands change little,
  * old evidence fades, so a change of style is noticed,
  * every estimate stays within fixed limits, whatever they show us.
"""
from dataclasses import dataclass, field, replace

import numpy as np

from toolkit.behaviour import (CENTRES, FACING, FIRST_FACING, FIRST_FREE, FIRST_RAISED, FREE, OPEN, PLAYER, RAISED, STEPS,
                               STRANGER, ActionModel, betting_cut, folding_cuts)

WEAK = 0.4      # a bet with a hand below this place counts as a bluff


@dataclass
class Record:
    """Fading counts for one kind of situation."""
    seen: float = 0.0           # decisions
    pushed: float = 0.0         # bets and raises
    sizes: float = 0.0          # sum of their sizes, as shares of the pot
    faced: float = 0.0          # decisions with something to call that were not raises
    folded: float = 0.0         # ... of which they folded
    price: float = 0.0          # sums over those decisions, with prices counted from USUAL_PRICE:
    price2: float = 0.0         #   of the price, of its square,
    folded_price: float = 0.0   #   and of the price when they folded
    shown: float = 0.0          # bets and raises whose hand we saw at showdown
    shown_weak: float = 0.0
    strong: float = 0.0         # very good hands we saw at showdown that could bet or raise here
    strong_pushed: float = 0.0  # ... and did
    crowd: np.ndarray = field(default_factory=lambda: np.zeros(STEPS))      # the hands they may have had then

    def fade(self, keep):
        for name in self.__dataclass_fields__:
            setattr(self, name, getattr(self, name) * keep)


class _WhenNeeded(dict):
    """The habits per situation. Each is worked out when somebody asks for it."""

    def __init__(self, work_out):
        super().__init__()
        self.work_out = work_out

    def __missing__(self, spot):
        self[spot] = found = self.work_out(spot)
        return found


class OpponentModel:
    MEMORY = 250                # after this many hands old evidence counts for about a third
    STRANGER_WEIGHT = {OPEN: 5, FIRST_FREE: 8, FIRST_FACING: 5, FIRST_RAISED: 5, FREE: 12, FACING: 12, RAISED: 8}
    SIZE_WEIGHT = 2             # a player's own sizes show after a bet or two
    BIGGEST = 3.0               # an all-in says little about usual sizes
    USUAL_PRICE = 0.45
    USUAL_BLUFFS = {OPEN: 0.03, FIRST_FREE: 0.08, FIRST_FACING: 0.20, FIRST_RAISED: 0.15, FREE: 0.15, FACING: 0.15,
                    RAISED: 0.20}
    SLOPE_WEIGHT = 3.0          # how firmly we hold on to the usual effect of the price
    LIMITS = {"often": (0.01, 0.92), "folds": (0.02, 0.95), "slope": (0.2, 2.5), "bluffs": (0.02, 0.45)}

    CROWDS = True               # reckon with better hands than average where weak ones have been folded
    EVEN = 1.0                  # an even spread of hands counts as so many decisions
    STRONG = 0.85               # a very good hand
    STRONG_WEIGHT = 8           # how firmly we hold on to the usual rate of betting them. None: don't learn it

    def __init__(self, people=None, shapes=None):
        """`people` and `shapes`: how a typical player acts in this game (see behaviour.py)."""
        self.people, self.shapes = people or STRANGER, shapes or PLAYER
        self.records = {spot: Record() for spot in STRANGER}
        self._habits = _WhenNeeded(self._habit)
        self._habits.update(self.people)            # exactly the stranger, until we see something
        self._untouched = True
        self.model = ActionModel(self._habits)      # their habits as we now see them

    def saw(self, event):
        """Count one action (a reader.Seen)."""
        if not event.free and event.kind == "check":
            return                      # all-in: they had no choice
        r = self.records[event.spot]
        r.seen += 1
        if event.kind in ("bet", "raise"):
            r.pushed += 1
            r.sizes += min(event.size, self.BIGGEST)
        elif event.price > 0:
            price, fold = event.price - self.USUAL_PRICE, event.kind == "fold"
            r.faced += 1
            r.folded += fold
            r.price += price
            r.price2 += price * price
            r.folded_price += fold * price
        self._outdated(event.spot)

    def met(self, event, places, weights):
        """The hands they may have had just before this action, and how good each was."""
        if self.CROWDS:
            steps = np.minimum((places * STEPS).astype(int), STEPS - 1)
            self.records[event.spot].crowd += np.bincount(steps, weights, STEPS)
            self._outdated(event.spot)

    def saw_hand(self, event, place):
        """At showdown: they had a hand of this place when they took this action."""
        if event.kind in ("bet", "raise"):
            r = self.records[event.spot]
            r.shown += 1
            r.shown_weak += place < WEAK
            self._outdated(event.spot)
        if self.STRONG_WEIGHT and event.free and place > self.STRONG:
            r = self.records[event.spot]
            r.strong += 1
            r.strong_pushed += event.kind in ("bet", "raise")
            self._outdated(event.spot)

    def hand_over(self):
        for r in self.records.values():
            r.fade(1 - 1 / self.MEMORY)
        self._habits.clear()
        self._untouched = False

    def _outdated(self, spot):
        """Work out this habit again when it is next asked for. The first time, all of them."""
        if self._untouched:
            self._habits.clear()
            self._untouched = False
        self._habits.pop(spot, None)

    def _within(self, name, value):
        low, high = self.LIMITS[name]
        return min(high, max(low, value))

    def _habit(self, spot):
        base, one, r, weight = self.people[spot], self.shapes[spot], self.records[spot], self.STRANGER_WEIGHT[spot]
        known = r.seen / (r.seen + weight)          # 0: a stranger, towards 1: we know them well
        total = r.crowd.sum()
        crowd = (r.crowd + self.EVEN / STEPS) / (total + self.EVEN) if total else None
        usual = base.often if crowd is None else float(base.aggression(CENTRES) @ crowd)
        often = self._within("often", (r.pushed + weight * usual) / (r.seen + weight))
        habit = {"often": often, "size": (r.sizes + self.SIZE_WEIGHT * base.size) / (r.pushed + self.SIZE_WEIGHT)}
        if base.folds:
            level, slope = self._folding(base, r, weight, crowd)
            habit["folds"], habit["cheap"] = slope, self.USUAL_PRICE - level / slope
            habit["fold_width"] = base.fold_width + (one.fold_width - base.fold_width) * known
            if crowd is not None:
                habit["fold_cuts"] = folding_cuts(habit["fold_width"], crowd)
        bluffs = self._within("bluffs", (r.shown_weak + 8 * self.USUAL_BLUFFS[spot]) / (r.shown + 8))
        # The curve's floor is the betting rate of weak hands: their share of all bets,
        # spread over the weakest hands they have.
        weak = WEAK if crowd is None else max(0.1, float(crowd[CENTRES < WEAK].sum()))
        low = min(bluffs * often / weak, 0.9 * often)
        high = base.high + (one.high - base.high) * known
        if self.STRONG_WEIGHT and r.strong:
            high = min(1.0, (r.strong_pushed + self.STRONG_WEIGHT * high) / (r.strong + self.STRONG_WEIGHT))
        habit["low"] = low
        habit["high"] = max(high, min(1.0, low + 1.15 * (often - low)))
        habit["width"] = base.width + (one.width - base.width) * known
        if crowd is not None:
            share = min(1.0, max(0.0, (often - low) / (habit["high"] - low)))
            habit["bet_cut"] = betting_cut(share, habit["width"], crowd)
        return replace(base, **habit)

    def _folding(self, base, r, weight, crowd):
        """How often they fold at the usual price, and how fast that grows with the price.

        A straight line through what we saw (least squares), held near the typical player's line.
        We mostly learn the level: some players fold to anything, however small the raise.
        """
        slope0 = base.folds
        level0 = max(0.0, slope0 * (self.USUAL_PRICE - base.cheap))
        if crowd is not None:
            level0 = float(base.folding(CENTRES, self.USUAL_PRICE) @ crowd)
        a, b, c = r.faced + weight, r.price, r.price2 + self.SLOPE_WEIGHT
        x, y = r.folded + weight * level0, r.folded_price + self.SLOPE_WEIGHT * slope0
        slope = self._within("slope", (a * y - b * x) / (a * c - b * b))
        return self._within("folds", (x - b * slope) / a), slope
