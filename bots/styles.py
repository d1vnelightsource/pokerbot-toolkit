"""The tuning pool: simple opponents with clear habits, cheap enough to play by the thousand.

They judge a hand by its chance against a random hand (`strength`). None of them reads our
range, which is realistic: most entrants will not either.
"""
import time

from toolkit.actions import CALL, CHECK, FOLD, Action, raise_to
from toolkit.knowledge import knowledge_for
from toolkit.odds import odds_for
from toolkit.reader import OpponentReader
from toolkit.strategy import Strategy


class Styled(Strategy):
    """Shared tools. Subclasses decide what to do when they may bet and when they face one."""

    def __init__(self, variant, seed=None, now=time.perf_counter):
        super().__init__(variant, seed, now)
        self.odds = odds_for(variant, seed, now)
        self.knowledge = knowledge_for(variant, self.odds)

    def strength(self, obs):
        """Chance to win against a random hand, using any card they have shown us."""
        return self.knowledge.simple(obs)

    def decide(self, obs, budget):
        for kind in self.variant.special_classes:
            if kind in obs.kinds:
                return Action("bid", self.bid(obs)) if kind == "bid" else self.special.act(obs, kind, 0.5)
        s = self.strength(obs)
        return self.facing_bet(obs, s, obs.to_call / (obs.pot + obs.to_call)) if obs.to_call else self.open(obs, s)

    @staticmethod
    def bet(obs, share):
        """Bet or raise by a share of the pot (after calling). Falls back to a call or check."""
        if "raise" not in obs.kinds:
            return CALL if obs.to_call else CHECK
        return raise_to(max(obs.raise_min, obs.opp_wager + int(share * (obs.pot + obs.to_call))))

    def first_round(self, obs):
        return self.variant.first_round(obs.street)

    # What makes each bot different:
    def bid(self, obs):
        return 0

    def open(self, obs, s):
        return CHECK

    def facing_bet(self, obs, s, price):
        return CALL


class Template(Styled):
    """The sample bot from the organisers' guide, mistake included: it bids its whole stack.
    Many beginners will start from it."""

    def bid(self, obs):
        return obs.my_stack


class Maniac(Styled):
    """Bets and raises with almost anything."""

    def bid(self, obs):
        return int(self.rng.random() * obs.pot)

    def open(self, obs, s):
        return self.bet(obs, self.rng.uniform(0.5, 1.5)) if self.rng.random() < 0.75 else CHECK

    def facing_bet(self, obs, s, price):
        if self.rng.random() < (0.6 if self.first_round(obs) and obs.to_call <= 20 else 0.3):
            return self.bet(obs, self.rng.uniform(0.5, 1.5))
        return CALL if s > price - 0.1 else FOLD


class Tight(Styled):
    """Waits for good hands, bets them, and gives up easily."""

    def bid(self, obs):
        return 20

    def open(self, obs, s):
        return self.bet(obs, 0.6) if s > (0.60 if self.first_round(obs) else 0.72) else CHECK

    def facing_bet(self, obs, s, price):
        if self.first_round(obs):
            if s > 0.60 and obs.opp_wager <= 60:
                return self.bet(obs, 0.8)
            return CALL if s > 0.52 + 0.3 * price else FOLD
        if s > 0.90:
            return self.bet(obs, 0.8)
        return CALL if s > max(0.55, price + 0.15) else FOLD


class BluffHeavy(Styled):
    """Bets its best and its worst hands, checks the middle, and folds to resistance."""

    def bid(self, obs):
        return obs.pot // 2

    def open(self, obs, s):
        if s > 0.68 or (s < 0.42 and self.rng.random() < 0.6):
            return self.bet(obs, self.rng.uniform(0.7, 1.0))
        return CHECK

    def facing_bet(self, obs, s, price):
        if self.first_round(obs) and obs.to_call <= 20:
            return self.bet(obs, 0.8) if self.rng.random() < 0.55 else CALL if s > 0.45 else FOLD
        if s > 0.88 or self.rng.random() < 0.12:
            return self.bet(obs, 0.9)
        return CALL if s > price + 0.10 else FOLD


class Adaptive(Styled):
    """Starts sensible, then leans on what it sees: bluffs those who fold, calls those who bluff."""

    def __init__(self, variant, seed=None, now=time.perf_counter):
        super().__init__(variant, seed, now)
        self.reader = OpponentReader(variant)
        self.our_bets = self.their_folds = 0
        self.their_chances = self.their_bets = 0

    def on_hand_start(self, obs, budget):
        super().on_hand_start(obs, budget)
        self.reader.reset()

    def acted(self, obs, action):
        self.reader.acted(obs, action)
        self.our_bets += action.kind == "raise"

    def on_hand_end(self, obs, budget):
        self.their_folds += self.reader.they_folded(obs)

    def decide(self, obs, budget):
        for event in self.reader.read(obs):
            if event.free and event.price == 0:
                self.their_chances += 1
                self.their_bets += event.kind in ("bet", "raise")
        return super().decide(obs, budget)

    def folds(self):
        """How often they fold to our bets, starting from a guess of 40% worth ten bets."""
        return (self.their_folds + 4) / (self.our_bets + 10)

    def aggression(self):
        return (self.their_bets + 4) / (self.their_chances + 10)

    def bid(self, obs):
        s = self.strength(obs)
        return int(obs.pot * s * (1 - s))       # the card matters most with a middling hand

    def open(self, obs, s):
        if s > 0.66 - 0.15 * (0.4 - self.folds()):
            return self.bet(obs, 0.65)
        bluff = 0.15 + 2.0 * (self.folds() - 0.4)
        return self.bet(obs, 0.65) if s < 0.45 and self.rng.random() < bluff else CHECK

    def facing_bet(self, obs, s, price):
        caution = 0.08 - 0.25 * (self.aggression() - 0.4)
        if s > 0.86:
            return self.bet(obs, 0.75)
        if self.first_round(obs) and obs.to_call <= 20 and s > 0.5:
            return self.bet(obs, 0.75)
        return CALL if s > price + caution else FOLD


class Deceiver(Adaptive):
    """Built to exploit bots that learn. It folds to almost every bet and never raises until we
    have learned to bluff it; then it calls and raises as if nothing had happened. When we have
    adjusted to that, it starts over."""

    MEEK, FIERCE = 200, 120         # hands in each mood

    def fierce(self, obs):
        return (obs.hand_num - 1) % (self.MEEK + self.FIERCE) >= self.MEEK

    def open(self, obs, s):
        if self.fierce(obs):
            return self.bet(obs, 0.9) if s > 0.45 else CHECK
        return CHECK if s < 0.8 else self.bet(obs, 0.5)

    def facing_bet(self, obs, s, price):
        if self.fierce(obs):
            if s > 0.75:
                return self.bet(obs, 1.0)
            return CALL if s > price - 0.08 else FOLD
        if self.first_round(obs):
            return CALL if s > price + 0.12 else FOLD
        return CALL if s > 0.85 else FOLD
