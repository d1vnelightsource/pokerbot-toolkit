"""Follows the opponent's range through each hand: cards seen, cards shown, actions taken.

Several theories about the opponent run side by side (toolkit/theories.py): a player with
habits, which we learn, and a balanced expert. Each has its own idea of what they hold after the
actions we saw. Theories that predict their actions and
showdowns better gain weight, in this hand and for the hands to come.
"""
import math

import numpy as np

from toolkit.behaviour import situation
from toolkit.cards import to_mask
from toolkit.config import FULL_EFFORT, MINIMAL_EFFORT
from toolkit.knowledge import knowledge_for
from toolkit.ranges import STRANGER_TRUST, Range
from toolkit.reader import OpponentReader
from toolkit.theories import Expert, Habits


GRID = np.linspace(0, 1, 101)


class RangeTracker:
    AT_FIRST = {"habits": 0.65, "expert": 0.35}     # how likely each theory is for a stranger
    MOST = 3.0                  # no theory's log-odds against the habits leave +-MOST: we stay ready to be surprised
    ONE_ACTION = 1.5            # ... or move by more than this at a time
    FADE = 0.99                 # per hand, so that a change of style shows
    WORTH_ASKING = 0.1          # in a hurry, theories less likely than this are not asked for predictions

    def __init__(self, variant, odds, model, trust=STRANGER_TRUST, learn=None, expert=None):
        """`model` predicts actions. If `learn` (an OpponentModel) is given, it counts
        everything they do, and its picture of them replaces `model`. `expert` (a
        blueprint.Follower) adds the second theory."""
        self.variant = variant
        self.knowledge = knowledge_for(variant, odds)
        self.learn = learn
        self._fixed_model = model
        self.trust = trust
        self.reader = OpponentReader(variant)
        self.theories = [Habits(variant, lambda: self.model)] + ([Expert(expert)] if expert else [])
        self.ranges = []        # their range according to each theory: the same hands, other weights
        self.hand_num = None
        self.log = []           # opponent actions this hand
        self._curves = []       # ... and what each theory made of them, for every place (GRID)
        self._seen = None       # the last observation handled
        self.hurry = False
        # Log-odds of each theory against the first one.
        self._usual = np.array([math.log(self.AT_FIRST[t.name] / self.AT_FIRST["habits"]) for t in self.theories])
        self._learned = np.zeros(len(self.theories))        # what past hands add
        self._now = self._usual.copy()

    def start(self, obs):
        self.hand_num = obs.hand_num
        self._seen = None
        self.reader.reset()
        self.log, self._curves = [], []
        self.ranges = [self.knowledge.start(obs)] * len(self.theories)
        self._now = self._usual + self._learned
        for theory in self.theories:
            theory.start_hand()

    @property
    def model(self):
        return self.learn.model if self.learn else self._fixed_model

    @property
    def everyone(self):
        return self.knowledge.everyone

    @property
    def beliefs(self):
        """How likely we now think each theory is. They add up to 1."""
        chance = np.exp(self._now - self._now.max())
        return chance / chance.sum()

    def belief(self, name):
        return next((float(b) for t, b in zip(self.theories, self.beliefs) if t.name == name), 0.0)

    @property
    def range(self):
        """What they may hold, with all theories weighed."""
        if len(self.ranges) == 1:
            return self.ranges[0]
        first = self.ranges[0]
        return Range(first.hands, sum(b * r.weights for b, r in zip(self.beliefs, self.ranges)), first.complete)

    def finish(self, obs):
        """Call at the end of the hand: learn from their last action and any hand they showed."""
        if obs.hand_num != self.hand_num:
            return
        for event in self.reader.finish(obs):
            self._handle(event, to_mask(obs.hand), FULL_EFFORT if self.knowledge.known(event) else None)
        if len(obs.opp_cards) == self.variant.hand_size(obs.street):
            self._shown(to_mask(obs.opp_cards))
        if self.learn is not None:
            self.learn.hand_over()
        gained = np.clip(self._now - self._usual - self._learned, -1.0, 1.0)
        self._learned = np.clip(self.FADE * (self._learned + gained), -self.MOST, self.MOST)

    def _shown(self, theirs):
        """They showed their hand: which theory saw it coming, and what were their bets worth?"""
        hands = self.ranges[0].hands
        at = int(np.searchsorted(hands, theirs))
        if at < len(hands) and hands[at] == theirs:
            self._weigh([r.weights[at] for r in self.ranges])
        if self.learn is not None:
            for event in self.log:
                if self.knowledge.known(event):
                    self.learn.saw_hand(event, self.knowledge.place_shown(theirs, event))

    def _weigh(self, chances):
        """Bayes' rule between the theories: how well did each predict what happened? One without
        an answer (None) keeps its place."""
        first = max(float(chances[0]), 1e-9)
        step = np.array([0.0 if c is None else math.log(max(float(c), 1e-9) / first) for c in chances])
        self._now = np.clip(self._now + np.clip(step, -self.ONE_ACTION, self.ONE_ACTION), -self.MOST, self.MOST)

    def acted(self, obs, action):
        """Call with the action really played, from Strategy.acted."""
        if obs.hand_num != self.hand_num:
            self.start(obs)
        self.reader.acted(obs, action)
        self.knowledge.acted(obs, action)
        for theory in self.theories:
            theory.acted(obs, action)

    def see(self, obs, effort=FULL_EFFORT):
        """Update the range for everything new in this observation, and return it.

        Pass `budget.effort` so that the work shrinks as the match clock runs down.
        """
        if obs.hand_num != self.hand_num:
            self.start(obs)         # the hand-start callback failed or was skipped
        if obs is self._seen:
            return self.range       # never count the same action twice
        self._seen = obs
        self.hurry = effort is MINIMAL_EFFORT
        mine = to_mask(obs.hand)
        self.knowledge.effort = effort
        events = self.reader.read(obs)
        for event in events:
            if event.street != obs.street:
                self._handle(event, mine, effort)
        again = self.knowledge.dealt_again(obs)
        if again is not None:
            self._rebuild(*again)
        for event in events:
            if event.street == obs.street:
                self._handle(event, mine, effort)
        self.ranges = self._level(self.knowledge.narrow(self.ranges, obs))
        return self.range

    def _rebuild(self, fresh, places_then):
        """Their hand has changed. Go through everything they did in this hand again, for a fresh set
        of hands they may hold now."""
        self.ranges = [fresh] * len(self.theories)
        for event, curves in self._curves:
            places = places_then(event)
            self.ranges = [r.update(np.interp(places, GRID, curve), self.trust) for r, curve in zip(self.ranges, curves)]

    def _level(self, ranges):
        """All ranges must list the same hands. A theory that has ruled out everything joins the
        first one that has not; if none is left, nothing changes."""
        alive = next((r for r in ranges if len(r)), None)
        if alive is None:
            return self.ranges
        return [r if len(r) == len(alive) else alive for r in ranges]

    def _handle(self, event, mine, effort):
        """One action of theirs. With `effort` None it is only counted, not used on the range."""
        self.log.append(event)
        if self.learn is not None:
            self.learn.saw(event)
        forced = event.kind == "check" and not event.free       # someone is all-in: no choice
        ranges = self.knowledge.possible(self.ranges, event, mine)
        if effort and not forced and len(ranges[0]) and len({len(r) for r in ranges}) == 1:
            # Judge the action on the board as it was when they acted.
            places = self.knowledge.places_at(ranges[0].hands, event, mine, effort)
            if self.learn is not None:
                self.learn.met(event, places, ranges[0].weights if len(ranges) == 1 else
                               sum(b * r.weights for b, r in zip(self.beliefs, ranges)))
            found = [theory.likelihood(event, places) for theory in self.theories]
            # Habits only predict that they bet, not how much, so all are compared on that.
            self._weigh([None if f is None else f[1] @ r.weights for f, r in zip(found, ranges)])
            self.ranges = [r.update((f or found[0])[0], self.trust) for f, r in zip(found, ranges)]
            if self.knowledge.hands_change:     # we may have to go through this action again later
                curves = [theory.likelihood(event, GRID) for theory in self.theories]
                self._curves.append((event, [(c or curves[0])[0] for c in curves]))
        for theory in self.theories:
            theory.saw(event)

    # --- what they will do next -------------------------------------------------------------------
    def _asked(self):
        """The theories after the first that are worth asking for predictions."""
        return [k for k, b in enumerate(self.beliefs) if k and (b >= self.WORTH_ASKING or not self.hurry)]

    def _shares(self):
        """For each hand: how likely each theory is, given that they hold this hand."""
        weights = np.array([b * r.weights for b, r in zip(self.beliefs, self.ranges)])
        return weights / np.maximum(weights.sum(axis=0), 1e-15)

    def if_we_wait(self, obs, places, free):
        """For each hand they may hold: their chance to bet if we check or limp now."""
        if not free:
            return np.zeros(len(places))
        first, asked = self.theories[0].if_we_wait(obs, places), self._asked()
        if not asked:
            return first
        shares = self._shares()
        total = shares[0] * first
        for k in asked:
            answer = self.theories[k].if_we_wait(obs, places)
            total = total + shares[k] * (first if answer is None else answer)
        return total

    def if_we_bet(self, obs, targets, places, prices, free, ahead=False):
        """Their chances to fold, call and raise if we bet or raise to one of `targets`: arrays with a
        row per target and a column per hand they may hold. `ahead`: `obs` is a situation we only
        imagine. The expert's table has no place for that, so only their habits count."""
        first = self.theories[0].if_we_bet(obs, targets, places, prices, free)
        asked = [] if ahead else self._asked()
        if not asked:
            return first
        shares = self._shares()
        total = {kind: shares[0] * chance for kind, chance in first.items()}
        for k in asked:
            for kind, chance in self.theories[k].if_we_bet(obs, targets, places, prices, free).items():
                empty = np.isnan(chance[:, 0])
                if empty.any():
                    chance[empty] = first[kind][empty]
                total[kind] += shares[k] * chance
        return total

    def usual_bet(self, obs):
        """The bet to expect from them if nobody has bet yet, as a share of the pot."""
        return self.model.habits[situation(self.variant.first_round(obs.street), 0, False)].size
