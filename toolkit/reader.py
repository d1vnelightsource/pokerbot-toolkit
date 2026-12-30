"""Work out what the opponent did since our last turn, from the public state alone."""
from collections import namedtuple

from toolkit.behaviour import FREE, OPEN, situation

# kind: bet, raise, call, check or fold.  size: chips added beyond a call, as a share of the pot
# before their action.  price: what they had to call, as a share of the pot.
# board: the board when they acted.  to: their total wager on that street afterwards.
# free: could they have bet or raised? If not, a check says nothing about their hand.
# spot: the kind of situation they were in, see behaviour.py.
# all_in: their bet leaves nobody anything to bet with.
Seen = namedtuple("Seen", ["street", "kind", "to", "size", "price", "board", "free", "spot", "all_in"])


class OpponentReader:
    """Feed it every observation of a hand, and every action we take."""

    def __init__(self, variant):
        self.variant = variant
        self.reset()

    def reset(self):
        self._last = None       # our last betting decision: (obs, action)
        self._ended = False     # have we reported how that street ended?

    def acted(self, obs, action):
        if action.kind not in self.variant.special_classes:
            self._last, self._ended = (obs, action), False

    def read(self, obs):
        """Opponent actions we haven't reported yet, oldest first. Call once per observation.

        In a special phase (auction, exchange) this tells how the betting before it ended.
        """
        seen = []
        last, ours = self._last if self._last else (None, None)
        same_street = last is not None and last.street == obs.street

        if last is not None and not same_street and not self._ended:
            seen += self._end_of_street()
        if any(kind in obs.kinds for kind in self.variant.special_classes):
            return seen
        if same_street:
            if obs.to_call > 0:
                already_bet = ours.kind == "raise" or last.opp_wager > 0
                seen.append(self._make(last, ours, "raise" if already_bet else "bet", obs.opp_wager))
            else:
                seen.append(self._make(last, ours, "check", obs.opp_wager))
        elif not self.variant.acts_first(obs):
            seen.append(self._opening(obs))
        return seen

    def finish(self, obs):
        """At the end of a hand: how the opponent answered our last action, if not reported yet."""
        if self._ended:
            return []
        if self._last is None:
            # We never got a turn: the small blind folded at once.
            if not (obs.is_bb and self.they_folded(obs)):
                return []
            self._ended = True
            small, big = self.variant.limits.small_blind, self.variant.limits.big_blind
            return [Seen(self.variant.rounds[0], "fold", small, 0.0, (big - small) / (big + small), (), True, OPEN, False)]
        if self.they_folded(obs):
            self._ended = True
            last, ours = self._last
            return [self._make(last, ours, "fold", last.opp_wager)]
        return self._end_of_street()

    def _end_of_street(self):
        """The street we last acted on has finished since. How did it end?"""
        self._ended = True
        last, ours = self._last
        if ours.kind == "raise":
            return [self._make(last, ours, "call", ours.value)]
        if ours.kind == "check" and self._check_was_answered(last):
            return [self._make(last, ours, "check", last.opp_wager)]
        if ours.kind == "call" and self.variant.first_round(last.street) and not last.is_bb \
                and last.opp_wager == self.variant.limits.big_blind:
            return [self._make(last, ours, "check", last.opp_wager)]        # we limped
        return []

    def they_folded(self, obs):
        """At the end of a hand: did the opponent fold to a bet of ours?

        Wagers are level at a showdown. If ours is larger when the hand ends, they gave up.
        """
        return obs.terminal and obs.my_wager > obs.opp_wager

    def _check_was_answered(self, last):
        """After our check, did the opponent still get to act on that street?"""
        if self.variant.first_round(last.street):
            return last.is_bb and self.variant.limp_reopens
        return self.variant.acts_first(last)

    def _opening(self, obs):
        """They acted before us on this street."""
        blind = self.variant.limits
        first = self.variant.first_round(obs.street)
        before = blind.small_blind if first else 0
        mine = blind.big_blind if first else 0
        pot = obs.pot - (obs.opp_wager - before)
        owed = mine - before
        free = obs.my_stack > 0 and (obs.opp_stack > 0 or obs.to_call > 0)
        spot = OPEN if first else FREE
        rest = (owed / pot, obs.board, free, spot)
        if obs.to_call > 0:
            size = (obs.opp_wager - mine) / (pot + owed)
            all_in = min(obs.opp_stack, obs.my_stack - obs.to_call) <= 0
            return Seen(obs.street, "raise" if first else "bet", obs.opp_wager, size, *rest, all_in)
        return Seen(obs.street, "call" if first else "check", obs.opp_wager, 0.0, *rest, False)

    def _make(self, last, ours, kind, to):
        """An action that answered ours."""
        wager = {"raise": ours.value, "call": last.opp_wager}.get(ours.kind, last.my_wager)
        pot = last.pot + wager - last.my_wager
        owed = max(0, wager - last.opp_wager)
        extra = max(0, to - wager)
        ours_left = last.my_stack - (wager - last.my_wager)
        free = ours_left > 0 and last.opp_stack > owed
        first = self.variant.first_round(last.street)
        spot = situation(first, owed, last.opp_wager > (self.variant.limits.big_blind if first else 0))
        all_in = extra > 0 and min(last.opp_stack - owed, ours_left) - extra <= 0
        return Seen(last.street, kind, to, extra / (pot + owed), owed / pot, last.board, free, spot, all_in)
