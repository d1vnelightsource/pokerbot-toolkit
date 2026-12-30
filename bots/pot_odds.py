"""Pool opponent: estimates its equity and compares it with the price. Never bluffs.

Also the first real user of the odds engine, so it doubles as its test in full matches.
"""
import time

from toolkit.actions import CALL, CHECK, FOLD, Action, raise_to
from toolkit.behaviour import ActionModel
from toolkit.cards import to_mask
from toolkit.odds import odds_for
from toolkit.strategy import Strategy
from toolkit.tracker import RangeTracker


class PotOdds(Strategy):
    MARGIN = 0.03       # call only with a little more than the price demands
    BET_FROM = 0.62     # bet or raise for value from this equity
    RAISE_FROM = 0.78

    def __init__(self, variant, seed=None, now=time.perf_counter):
        super().__init__(variant, seed, now)
        self.odds = odds_for(variant, seed, now)
        self.tracker = RangeTracker(variant, self.odds, ActionModel())

    def on_hand_start(self, obs, budget):
        super().on_hand_start(obs, budget)
        self.tracker.start(obs)

    def acted(self, obs, action):
        self.tracker.acted(obs, action)

    def decide(self, obs, budget):
        opp = self.tracker.see(obs, budget.effort)
        for kind in self.variant.special_classes:
            if kind in obs.kinds:
                return Action("bid", 0) if kind == "bid" else self.special.act(obs, kind, 0.5)
        if self.tracker.knowledge.hands_change or self.variant.use_hole:        # quicker there
            equity = float(self.tracker.knowledge.wins(opp, obs, budget.effort) @ opp.weights)
        else:
            equity = self.odds.equity(to_mask(obs.hand), to_mask(obs.board), opp, self.variant.board_cards,
                                      budget=budget).value
        pot = obs.pot + obs.to_call
        if obs.to_call:
            if equity >= self.RAISE_FROM and "raise" in obs.kinds:
                return raise_to(obs.opp_wager + int(0.75 * pot))
            return CALL if equity >= obs.to_call / pot + self.MARGIN else FOLD
        if equity >= self.BET_FROM and "raise" in obs.kinds:
            return raise_to(obs.opp_wager + max(self.variant.limits.big_blind, int(0.6 * pot)))
        return CHECK
