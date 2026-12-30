"""A population of plausible rival bots: odds, range reading, value bets and bluffs, each with
its own random personality. Our best stand-in for the field of a real tournament.

Every match draws a new personality from the bot's seed, so results against this bot are
averages over many different rivals, and there is no single rival to overfit to.
"""
import random
import time
from dataclasses import dataclass

from toolkit.actions import CALL, CHECK, FOLD, Action, raise_to
from toolkit.behaviour import ActionModel
from toolkit.cards import to_mask
from toolkit.config import MINIMAL_EFFORT
from toolkit.odds import odds_for
from toolkit.strategy import Strategy
from toolkit.tracker import RangeTracker


@dataclass(frozen=True)
class Style:
    trust: float            # how much it reads into our actions; half of them read nothing
    open_from: float        # raises before the flop from this equity
    bet_from: float         # bets for value from this equity, and how much of the pot
    bet_size: float
    raise_from: float
    raise_size: float
    call_margin: float      # how much better than the price a call must be
    bluff: float            # how often it bluffs with a weak hand when it may bet
    bluff_below: float
    bluff_raise: float
    trap: float             # how often it hides a very strong hand
    size_tell: float        # 0 = same size always, 1 = stronger hands bet bigger
    bid: float              # auction bid for a middling hand, as a share of the pot
    sloppy: float           # how badly it chooses in other special phases, see SpecialPlay.sloppy


def draw_style(rng):
    u = rng.uniform
    return Style(trust=rng.choice((0.0, u(0.2, 0.8))), open_from=u(0.42, 0.60), bet_from=u(0.55, 0.76), bet_size=u(0.4, 1.2),
                 raise_from=u(0.72, 0.90), raise_size=u(0.6, 1.2), call_margin=u(-0.02, 0.10),
                 bluff=u(0.0, 0.40), bluff_below=u(0.25, 0.45), bluff_raise=u(0.0, 0.10), trap=u(0.0, 0.4),
                 size_tell=rng.choice((0.0, 0.0, 1.0)), bid=u(0.0, 1.0),
                 sloppy=rng.choice((0.0, 0.03, 0.10)))


class Regular(Strategy):
    EFFORT = MINIMAL_EFFORT     # plays about as well as at full effort, in a third of the time

    def __init__(self, variant, seed=None, now=time.perf_counter):
        super().__init__(variant, seed, now)
        self.style = draw_style(random.Random(f"personality {self.seed}"))
        self.odds = odds_for(variant, self.seed, now)
        self.tracker = RangeTracker(variant, self.odds, ActionModel(), self.style.trust)
        self.special.sloppy = self.style.sloppy

    def on_hand_start(self, obs, budget):
        super().on_hand_start(obs, budget)
        self.tracker.start(obs)

    def acted(self, obs, action):
        self.tracker.acted(obs, action)

    def equity(self, obs):
        opp = self.tracker.see(obs, self.EFFORT)
        if self.tracker.knowledge.hands_change or self.variant.use_hole:        # quicker there
            return float(self.tracker.knowledge.wins(opp, obs, self.EFFORT) @ opp.weights)
        return self.odds.equity(to_mask(obs.hand), to_mask(obs.board), opp, self.variant.board_cards,
                                max_s=self.EFFORT.max_s, target=self.EFFORT.target).value

    def decide(self, obs, budget):
        eq, st = self.equity(obs), self.style
        for kind in self.variant.special_classes:
            if kind in obs.kinds:
                if kind == "bid":
                    return Action("bid", int(st.bid * obs.pot * 4 * eq * (1 - eq)))
                return self.special.act(obs, kind, eq)
        hide = eq > 0.85 and self.rng.random() < st.trap
        if obs.to_call == 0:
            first = self.variant.first_round(obs.street)
            if eq >= (st.open_from if first else st.bet_from):
                return CHECK if hide else self.bet(obs, eq, st.bet_size)
            bluffs = eq < st.bluff_below and self.rng.random() < st.bluff
            return self.bet(obs, eq, st.bet_size) if bluffs else CHECK
        price = obs.to_call / (obs.pot + obs.to_call)
        if self.variant.first_round(obs.street) and obs.to_call <= self.variant.limits.small_blind:
            # Small blind to open: raise, limp or fold.
            return self.bet(obs, eq, st.bet_size) if eq >= st.open_from else CALL if eq > price + 0.05 else FOLD
        if eq >= st.raise_from:
            return CALL if hide else self.bet(obs, eq, st.raise_size)
        if eq >= price + st.call_margin:
            return CALL
        return self.bet(obs, eq, st.raise_size) if self.rng.random() < st.bluff_raise else FOLD

    def bet(self, obs, eq, share):
        if "raise" not in obs.kinds:
            return CALL if obs.to_call else CHECK
        share *= self.rng.uniform(0.85, 1.15) * (1 + self.style.size_tell * 2.0 * (eq - 0.65))
        return raise_to(max(obs.raise_min, obs.opp_wager + int(share * (obs.pot + obs.to_call))))
