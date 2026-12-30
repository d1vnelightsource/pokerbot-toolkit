"""How likely is each action, for each strength of hand, in each kind of situation?

Strength s is a hand's place among all hands, from 0 (worst) to 1 (best). Every curve is a
straight ramp between a low and a high value. STRANGER describes a typical player we know
nothing about, PLAYER the shape of one single player. The difference matters: each player
has a fairly sharp cut-off ("I raise the best fifth"), but it differs from player to player,
so the average over many of them is gradual. As evidence comes in, the opponent model moves
from the first to the second. All numbers were fitted to a million decisions of our
population of 60 rival bots.
"""
import math
from dataclasses import dataclass, field

import numpy as np

# Situations a player can be in.
OPEN = "open"                                   # small blind's very first decision
FIRST_FREE = "first round, free"                # first round, nothing to call
FIRST_FACING = "first round, facing a raise"
FIRST_RAISED = "first round, raised back"       # they raised and we raised again
FREE = "free"                                   # later rounds, nothing to call
FACING = "facing a bet"
RAISED = "raised back"                          # they bet and we raised


def situation(first, owed, opened):
    """In the first round? Anything to call? Have they already bet or raised in this round?"""
    if owed <= 0:
        return FIRST_FREE if first else FREE
    if first:
        return FIRST_RAISED if opened else FIRST_FACING
    return RAISED if opened else FACING


def _ramp(x):
    return np.minimum(np.maximum(x, 0.0), 1.0)      # much faster than np.clip on short arrays


# How a player's hands are spread over the places when they reach a situation: a share for each of these
# steps. Not evenly, because weak hands were folded earlier. So a player who bets a third of the time does
# not bet the best third of all hands, but the best third of the hands they still have.
STEPS = 20
CENTRES = (np.arange(STEPS) + 0.5) / STEPS


def betting_cut(share, width, crowd):
    """Where the ramp must sit for this share of the crowd to be above it."""
    middles = np.linspace(-width / 2, 1 + width / 2, 41)
    above = _ramp((CENTRES - middles[:, None]) / width + 0.5) @ crowd           # falls from 1 to 0
    return float(np.interp(share, above[::-1], middles[::-1]))


def folding_cuts(width, crowd):
    """For the fold ramp: which share of the crowd folds for every position of the ramp."""
    middles = np.linspace(-width / 2, 1, 41)
    widths = np.maximum(np.minimum(width, 2 * (1 - middles)), 1e-3)             # the best hands never fold
    below = 1 - _ramp((CENTRES - middles[:, None]) / widths[:, None] + 0.5) @ crowd
    return tuple(below), tuple(middles)


@dataclass(frozen=True)
class Habit:
    often: float                # how often they bet or raise here, over all hands
    low: float                  # ... with their weakest hands (bluffs)
    high: float                 # ... with their best hands
    width: float                # how gradual the change is, as a share of all hands
    folds: float = 0.0          # how fast the fold rate grows with the price
    cheap: float = 0.0          # the price up to which nobody folds
    fold_width: float = 1.0
    size: float = 0.85          # their usual bet or raise, as a share of the pot
    # If we know how their hands are spread in this situation (see betting_cut and folding_cuts):
    bet_cut: float = None
    fold_cuts: tuple = None

    def aggression(self, s):
        if self.bet_cut is not None:
            return self.low + (self.high - self.low) * _ramp((s - self.bet_cut) / self.width + 0.5)
        # Place the ramp so that the average over all hands comes out at `often`.
        share = min(1.0, max(0.0, (self.often - self.low) / (self.high - self.low)))
        half = self.width / 2
        if share < half:                        # the ramp runs into the top edge
            middle = 1 + half - math.sqrt(2 * self.width * share)
        elif share > 1 - half:                  # ... or into the bottom edge
            middle = math.sqrt(2 * self.width * (1 - share)) - half
        else:
            middle = 1 - share
        return self.low + (self.high - self.low) * _ramp((s - middle) / self.width + 0.5)

    def folding(self, s, price):
        """Chance to fold for a hand that isn't raising. `price` is what they must call, as a
        share of the pot including the bet; folding that share is the balanced answer. For an
        array of prices the result has one row per price."""
        rate = np.minimum(0.97, np.maximum(0.0, self.folds * (np.asarray(price, dtype=float) - self.cheap)))
        if self.fold_cuts is not None:
            middle = np.interp(rate, *self.fold_cuts)
            width = np.maximum(np.minimum(self.fold_width, 2 * (1 - middle)), 1e-3)
            return 1 - _ramp((s - middle[..., None]) / width[..., None] + 0.5)
        few = rate < self.fold_width / 2
        middle = np.where(few, np.sqrt(2 * self.fold_width * rate) - self.fold_width / 2, rate)
        # The best hands never fold, however big the bet: squeeze the ramp under the top.
        width = np.where(few, self.fold_width, np.minimum(self.fold_width, 2 * (1 - rate)))
        return 1 - _ramp((s - middle[..., None]) / width[..., None] + 0.5)


STRANGER = {
    OPEN: Habit(often=0.44, low=0.00, high=1.00, width=0.7, folds=0.15),
    FIRST_FREE: Habit(often=0.48, low=0.05, high=0.98, width=0.5),
    # Before the board every hand has some chance, so nobody folds to a cheap raise.
    FIRST_FACING: Habit(often=0.025, low=0.01, high=0.80, width=0.1, folds=1.3, cheap=0.32, fold_width=0.7),
    FIRST_RAISED: Habit(often=0.025, low=0.01, high=0.80, width=0.1, folds=1.4, cheap=0.31, fold_width=0.8),
    FREE: Habit(often=0.35, low=0.13, high=0.83, width=0.35),
    FACING: Habit(often=0.08, low=0.03, high=0.70, width=0.2, folds=1.2, cheap=0.12, fold_width=0.9),
    RAISED: Habit(often=0.08, low=0.04, high=0.85, width=0.2, folds=1.1, cheap=0.0, fold_width=0.6),
}


@dataclass(frozen=True)
class Shape:
    """The parts of a player's curves that don't depend on how loose or wild they are."""
    high: float
    width: float
    fold_width: float = 1.0


PLAYER = {
    OPEN: Shape(1.00, 0.12), FIRST_FREE: Shape(1.00, 0.15), FIRST_FACING: Shape(1.00, 0.10, 0.45),
    FIRST_RAISED: Shape(1.00, 0.10, 0.45), FREE: Shape(0.85, 0.22), FACING: Shape(0.75, 0.20, 0.60),
    RAISED: Shape(0.85, 0.15, 0.60),
}


@dataclass(frozen=True)
class ActionModel:
    habits: dict = field(default_factory=lambda: dict(STRANGER))
    size_tell: float = 1.5      # how strongly bigger bets mean better hands; 0 = not at all

    def chances(self, spot, s, price=0.0, free=True):
        """Probability of each action for every hand. They add up to 1 for each hand.

        `free` is False if they can't bet or raise because someone is all-in. With arrays for
        `price` and `free`, the results have one row per price.
        """
        habit = self.habits[spot]
        push = habit.aggression(s) * np.asarray(free, dtype=float)[..., None]
        if np.ndim(price) == 0 and price <= 0:
            return {"bet": push, "check": 1 - push}
        fold, stay = habit.folding(s, price), 1 - push
        return {"raise": push, "call": stay * (1 - fold), "fold": stay * fold}

    def chance_of(self, event, s):
        """Chance of an action we saw (a reader.Seen) for every hand they may hold, any size."""
        kind = "bet" if event.kind == "raise" and event.price <= 0 else event.kind
        return self.chances(event.spot, s, event.price, event.free)[kind]

    def likelihood(self, event, s, chance=None):
        """The same, taking the size of their bet as a hint: a bet bigger than usual for this
        player tends to be strong. Players differ far more from each other in size than each of
        them does from one bet to the next, so the size alone says little. Give `chance` if
        chance_of was already worked out."""
        chance = self.chance_of(event, s) if chance is None else chance
        if event.kind in ("bet", "raise") and self.size_tell:
            unusual = min(1.2, max(-0.5, event.size - self.habits[event.spot].size))
            chance = chance * np.exp(self.size_tell * unusual * (2 * s - 1))
        return chance
