"""Ideas about who we are playing. Each says how likely every action is for every hand.

The range tracker keeps all of them alive and believes the ones that predict best. A theory
answers None where it has nothing to say; the first theory always has an answer.

Tried and dropped: a third theory, "this player's actions mean nothing". It improved our
predictions against bots that act at random, which we beat anyway, and lost 31 chips a hand
against our own v04: a strong player's bluffs look erratic too, and we paid off its bets.
"""
import numpy as np

from toolkit.behaviour import situation


class Habits:
    """A player with habits: a cut-off in each kind of situation, learned as we go."""
    name = "habits"

    def __init__(self, variant, model):
        self.variant = variant
        self.model = model          # a function that returns the current ActionModel

    def start_hand(self):
        pass

    def saw(self, event):
        pass

    def acted(self, obs, action):
        pass

    def likelihood(self, event, places):
        """Chance of an action we saw for each hand: with the size it had, and with any size."""
        model = self.model()
        chance = model.chance_of(event, places)
        return model.likelihood(event, places, chance), chance

    def if_we_wait(self, obs, places):
        """If we check or limp now: the chance that each hand bets."""
        return self.model().chances(situation(self.variant.first_round(obs.street), 0, False), places)["bet"]

    def if_we_bet(self, obs, targets, places, prices, free):
        """If we bet or raise to one of `targets` now: each hand's chances to fold, call and raise.
        One row per target. `prices`: what they must call, as shares of the pot. `free`: could they
        still raise?"""
        first = self.variant.first_round(obs.street)
        spot = situation(first, 1, obs.opp_wager > (self.variant.limits.big_blind if first else 0))
        return self.model().chances(spot, places, prices, free)


class Expert:
    """A balanced player who follows the strategy we solved offline."""
    name = "expert"

    def __init__(self, follower):
        self.follower = follower
        self.start_hand, self.saw, self.acted = follower.start_hand, follower.saw, follower.acted
        self.likelihood = follower.likelihood

    def if_we_wait(self, obs, places):
        return self.follower.after_waiting(obs, places)

    def if_we_bet(self, obs, targets, places, prices, free):
        """Like Habits, but where the table has no answer, the row stays empty (nan)."""
        found = {kind: np.full((len(targets), len(places)), np.nan) for kind in ("fold", "call", "raise")}
        for i, answer in enumerate(self.follower.after_bets(obs, places, targets)):
            if answer:
                fold, call = answer
                push = np.maximum(0.0, 1.0 - fold - call)
                if not free[i]:                     # someone is all-in: raising is not possible
                    stay = np.maximum(1 - push, 1e-9)
                    fold, call, push = fold / stay, np.where(push < 1 - 1e-9, call / stay, 1.0), 0.0
                found["fold"][i], found["call"][i], found["raise"][i] = fold, call, push
        return found
