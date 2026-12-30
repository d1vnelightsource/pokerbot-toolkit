"""Held-out opponents. NEVER use these for tuning.

Only the acceptance gate (tools/gate.py) may play them. If a change was made because of a
result against one of these bots, that bot is no longer held out: move it to the pool and
write a new one here. They are built on other ideas than the pool, on purpose.
"""
import random
import time

from bots.regulars import Regular, draw_style
from bots.styles import Maniac, Styled, Tight
from toolkit.actions import CALL, CHECK, FOLD
from toolkit.reader import OpponentReader


class Stranger(Regular):
    """The held-out population: other individuals than the pool's regulars, some with habits
    the pool never shows. About a third change personality in mid-match, some never let go of
    a pot they have invested in, and some lose their nerve against big bets."""

    def __init__(self, variant, seed=None, now=time.perf_counter):
        super().__init__(variant, seed, now)
        rng = random.Random(f"stranger {self.seed}")
        self.style, self.later = draw_style(rng), draw_style(rng)
        self.switch_at = rng.randint(150, 850) if rng.random() < 0.35 else None
        self.stubborn = rng.random() < 0.25
        self.nervous = rng.random() < 0.25

    def decide(self, obs, budget):
        if self.switch_at and obs.hand_num >= self.switch_at:
            self.style, self.switch_at = self.later, None
        action = super().decide(obs, budget)
        if obs.to_call and action.kind in ("fold", "call"):
            invested = self.variant.limits.stack - obs.my_stack
            if self.stubborn and invested > obs.to_call and self.equity(obs) > 0.2:
                return CALL
            if self.nervous and obs.to_call > 0.9 * (obs.pot - obs.to_call) and self.equity(obs) < 0.75:
                return FOLD
        return action


class Trapper(Styled):
    """Hides strong hands: checks and calls with them, then strikes late."""

    def bid(self, obs):
        return obs.pot // 4

    def last_round(self, obs):
        return self.variant.rounds_left(obs.street) == 0

    def open(self, obs, s):
        if s > 0.82:
            return self.bet(obs, 1.0) if self.last_round(obs) else CHECK
        if 0.6 < s and self.rng.random() < 0.5:
            return self.bet(obs, 0.35)
        return CHECK

    def facing_bet(self, obs, s, price):
        if s > 0.85:
            return self.bet(obs, 1.0) if self.last_round(obs) else CALL
        if self.first_round(obs):
            return CALL if s > 0.42 + 0.25 * price else FOLD
        return CALL if s > price + 0.08 else FOLD


class OverBettor(Styled):
    """All or nothing: huge bets with great hands and a matching number of bluffs."""

    def bid(self, obs):
        return obs.pot

    def polar(self, obs, s, size):
        # Bluffs per value bet that leave a caller indifferent at this size.
        bluffs = 0.2 * size / (1 + size) / 0.35
        return s > 0.80 or (s < 0.35 and self.rng.random() < bluffs)

    def open(self, obs, s):
        size = self.rng.choice((1.5, 2.0, 3.0))
        return self.bet(obs, size) if self.polar(obs, s, size) else CHECK

    def facing_bet(self, obs, s, price):
        if s > 0.88 or (self.first_round(obs) and self.polar(obs, s + 0.15, 2.0)):
            return self.bet(obs, 2.0)
        return CALL if s > price + 0.04 else FOLD


class Switcher(Styled):
    """Plays one way until we have learned it, then the other. Built to fool opponent models."""

    def __init__(self, variant, seed=None, now=time.perf_counter):
        super().__init__(variant, seed, now)
        self.styles = Tight(variant, seed, now), Maniac(variant, seed, now)
        self.first_switch = self.second_switch = None

    def on_hand_start(self, obs, budget):
        super().on_hand_start(obs, budget)
        if self.first_switch is None:
            self.first_switch, self.second_switch = self.rng.randint(200, 400), self.rng.randint(500, 800)
        for style in self.styles:
            style.on_hand_start(obs, budget)

    def decide(self, obs, budget):
        wild = self.first_switch is not None and self.first_switch <= obs.hand_num < self.second_switch
        return self.styles[wild].decide(obs, budget)


class SmallBall(Styled):
    """Many small bets with many hands, few big pots."""

    def bid(self, obs):
        return 10

    def open(self, obs, s):
        return self.bet(obs, 0.33) if s > 0.45 or self.rng.random() < 0.2 else CHECK

    def facing_bet(self, obs, s, price):
        if self.first_round(obs) and obs.to_call <= 10:
            return self.bet(obs, 0.5) if s > 0.42 else FOLD
        if s > 0.92:
            return self.bet(obs, 0.5)
        return CALL if s > price + (0.02 if price < 0.25 else 0.12) else FOLD


class Exploiter(Styled):
    """Works out the value of each bet size from how often we have folded to that size."""

    SIZES = (0.33, 0.67, 1.0, 2.0)

    def __init__(self, variant, seed=None, now=time.perf_counter):
        super().__init__(variant, seed, now)
        self.reader = OpponentReader(variant)
        self.tried = {z: 6.0 for z in self.SIZES}
        self.folded = {z: 6.0 * z / (1 + z) for z in self.SIZES}    # start from "they defend correctly"
        self.last_size = None
        self.seen = self.bets = 0

    def on_hand_start(self, obs, budget):
        super().on_hand_start(obs, budget)
        self.reader.reset()
        self.last_size = None

    def acted(self, obs, action):
        self.reader.acted(obs, action)
        self.last_size = None
        if action.kind == "raise":
            share = (action.value - obs.opp_wager) / (obs.pot + obs.to_call)
            self.last_size = min(self.SIZES, key=lambda z: abs(z - share))
            self.tried[self.last_size] += 1

    def on_hand_end(self, obs, budget):
        if self.last_size and self.reader.they_folded(obs):
            self.folded[self.last_size] += 1

    def decide(self, obs, budget):
        for event in self.reader.read(obs):
            if event.free and event.price == 0:
                self.seen += 1
                self.bets += event.kind in ("bet", "raise")
        return super().decide(obs, budget)

    def bid(self, obs):
        return obs.pot // 3

    def best_bet(self, obs, s, value_now):
        """(chips gained, size) of the best bet, compared with not betting."""
        pot, best = obs.pot + obs.to_call, (value_now, None)
        for z in self.SIZES:
            fold = self.folded[z] / self.tried[z]
            called = max(0.0, s - 0.5 * fold * (1 - s) - 0.05)      # callers hold better hands
            value = fold * pot + (1 - fold) * (called * (1 + 2 * z) - z) * pot - obs.to_call
            best = max(best, (value, z), key=lambda x: x[0])
        return best

    def open(self, obs, s):
        _, size = self.best_bet(obs, s, 0.9 * s * obs.pot)
        return self.bet(obs, size) if size else CHECK

    def facing_bet(self, obs, s, price):
        pushy = (self.bets + 4) / (self.seen + 10)
        s = max(0.0, s - 0.35 * (1 - pushy) * price)        # a bet from a quiet player means more
        pot = obs.pot + obs.to_call
        call = s * pot - obs.to_call
        value, size = self.best_bet(obs, s - 0.05, max(0.0, call))
        if size and value > 0:
            return self.bet(obs, size)
        return CALL if call > 0 else FOLD
