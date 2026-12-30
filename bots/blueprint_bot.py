"""Plays the solved strategy and nothing else: balanced, and blind to who it is playing.

A sparring partner, and the measure of how good the table alone is. It bids in auctions like
our main strategy, so that the comparison is about the betting.
"""
import time

from toolkit.actions import CALL, CHECK, FOLD
from toolkit.blueprint import Blueprint, Follower
from toolkit.cards import FULL_DECK, to_mask
from toolkit.config import FULL_EFFORT
from toolkit.odds import odds_for
from toolkit.reader import OpponentReader
from toolkit.strategy import Strategy
from toolkit.tracker import RangeTracker


class BlueprintBot(Strategy):
    def __init__(self, variant, seed=None, now=time.perf_counter):
        super().__init__(variant, seed, now)
        self.odds = odds_for(variant, self.seed, now)
        self.tracker = RangeTracker(variant, self.odds, None)
        self.reader = OpponentReader(variant)
        self.follower = Follower(Blueprint(variant.solution), variant)

    def on_hand_start(self, obs, budget):
        super().on_hand_start(obs, budget)
        self.tracker.start(obs)
        self.reader.reset()
        self.follower.start_hand()

    def acted(self, obs, action):
        self.reader.acted(obs, action)
        self.follower.acted(obs, action)

    def decide(self, obs, budget):
        for event in self.reader.read(obs):
            self.follower.saw(event)
        self.special.saw(obs)
        if self.tracker.knowledge.hands_change:
            place = self.tracker.knowledge.rough(obs)
            for kind in self.variant.special_classes:
                if kind in obs.kinds:
                    return self.special.act(obs, kind, place)
            return self.play(obs, place)
        mine, board = to_mask(obs.hand), to_mask(obs.board)
        theirs = self.tracker.everyone.without(board).holding(to_mask(obs.opp_cards))
        for kind in self.variant.special_classes:
            if kind in obs.kinds:
                equity = self.odds.equity(mine, board, theirs, self.variant.board_cards, budget=budget)
                return self.special.act(obs, kind, equity.value)
        if obs.opp_cards and len(theirs):       # we have seen a card: how good is our hand against it?
            place = self.odds.equity(mine, board, theirs, self.variant.board_cards, budget=budget).value
        else:
            place = float(self.tracker.knowledge.places([mine], board, mine, budget.effort)[0])
        return self.play(obs, place)

    def play(self, obs, place):
        policy = self.follower.policy(obs, place)
        if policy:
            return self.rng.choices([a for a, _ in policy], [c for _, c in policy])[0]
        # Beyond the table: continue with hands that beat the price.
        if obs.to_call == 0:
            return CHECK
        return CALL if place > 1 - 0.75 * (1 - obs.to_call / (obs.pot + obs.to_call)) else FOLD
