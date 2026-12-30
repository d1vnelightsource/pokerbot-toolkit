"""Our main strategy: work out the expected value of every action and play the best one."""
import time

from toolkit.advisor import Advisor, Tuning
from toolkit.blueprint import Blueprint, Follower
from toolkit.clock import Level
from toolkit.odds import odds_for
from toolkit.opponent import OpponentModel
from toolkit.simple import rule_of_thumb
from toolkit.strategy import Strategy
from toolkit.tracker import RangeTracker


class Core(Strategy):
    TRUST = 0.95
    TUNING = Tuning()
    EXPERT = True       # consider that the opponent may play the solved, balanced strategy

    def __init__(self, variant, seed=None, now=time.perf_counter):
        super().__init__(variant, seed, now)
        self.odds = odds_for(variant, self.seed, now)
        self.opponent = OpponentModel(variant.people, variant.shapes)
        self.solution = Follower(Blueprint(variant.solution), variant) if variant.solution else None
        self.tracker = RangeTracker(variant, self.odds, None, self.TRUST, learn=self.opponent,
                                    expert=self.solution if self.EXPERT else None)
        self.advisor = Advisor(variant, self.TUNING)
        self._simple = False    # play this hand by rules of thumb, for lack of time?

    def on_hand_start(self, obs, budget):
        super().on_hand_start(obs, budget)
        self._simple = budget.level == Level.SIMPLE
        if not self._simple:
            self.tracker.start(obs)

    def on_hand_end(self, obs, budget):
        if not self._simple:
            self.tracker.finish(obs)

    def acted(self, obs, action):
        if not self._simple:
            self.tracker.acted(obs, action)

    def look(self, obs, effort):
        """Their range with, for each hand, its place and our chance against it."""
        opp, game = self.tracker.see(obs, effort), self.tracker.knowledge
        wins = game.wins(opp, obs, effort)
        return opp, game.places_now(opp.hands, obs, effort), wins

    def decide(self, obs, budget):
        self.special.saw(obs)
        # Once a hand is played simply it stays so: the tracker has missed part of it.
        self._simple = self._simple or budget.level == Level.SIMPLE
        if self._simple:
            opp, equity = None, self.tracker.knowledge.rough(obs)
        else:
            opp, places, wins = self.look(obs, budget.effort)
            equity = float(opp.weights @ wins)
        for kind in self.variant.special_classes:
            if kind in obs.kinds:
                return self.special.act(obs, kind, equity, opp)
        if self._simple:
            return rule_of_thumb(obs, equity, self.variant, self.rng)
        pot, firmness = obs.pot + obs.to_call, self.variant.firmness
        # The more they look like a balanced player, the more often we play balanced ourselves.
        if firmness and self.solution and self.rng.random() < self.tracker.belief("expert"):
            baseline = self.solution.policy(obs, self.tracker.knowledge.own_place(obs))
            if baseline:
                baseline = [(a, c) for a, c in baseline if c > 0.01]
                bets = sorted({a.value for a, _ in baseline if a.kind == "raise"})
                found = self.advisor.values(obs, opp.weights, places, wins, self.tracker, bets)
                return self.advisor.tilt(baseline, found, pot, self.rng, firmness)
        found = self.advisor.values(obs, opp.weights, places, wins, self.tracker)
        return self.advisor.choose(found, pot, self.rng)
