"""Match clock: how much time may this decision use, and how costly may it be?"""
import math
import time
from enum import IntEnum

from toolkit.config import FULL_EFFORT, MINIMAL_EFFORT, REDUCED_EFFORT


class Level(IntEnum):
    FALLBACK = 0    # do not run the strategy at all
    SIMPLE = 1      # rules of thumb, for a machine that is far too slow
    MINIMAL = 2     # the least that real calculations need
    REDUCED = 3
    FULL = 4


EFFORT = {Level.FULL: FULL_EFFORT, Level.REDUCED: REDUCED_EFFORT,
          Level.MINIMAL: MINIMAL_EFFORT, Level.SIMPLE: MINIMAL_EFFORT, Level.FALLBACK: MINIMAL_EFFORT}


class Budget:
    """Time allowance for one callback. Strategies poll `expired()` inside loops."""

    __slots__ = ("level", "effort", "soft_s", "hard_s", "_end", "_now")

    def __init__(self, level, soft_s, hard_s, now):
        self.level = level
        self.effort = EFFORT[level]     # what the odds engine may spend at this level
        self.soft_s = soft_s
        self.hard_s = hard_s
        self._now = now
        self._end = now() + soft_s

    def left(self):
        return self._end - self._now()

    def expired(self):
        return self._now() >= self._end


class MatchClock:
    """Tracks time used and shares out what is left.

    `used` is our best estimate of the engine's bill. It has two parts: time inside our
    own code, which we can shorten, and time outside it (sockets, waiting for a turn on
    a busy processor), which we can't. The second part is set aside for every hand still
    to come before any of the rest is spent on thinking.

    Thinking time is handed out as an allowance: each hand adds an equal share. That keeps
    the pace even. Without it, a strategy that uses all it may would burn the whole target
    early and have nothing left for later hands, or for a machine that gets slower.

    There are two allowances. The first keeps us inside our target and decides between full,
    reduced and minimal effort. The second runs up to a later limit and only matters if the
    machine is so slow that even minimal effort breaks the target: when it is used up, too,
    we play by rules of thumb until we have caught up.
    """

    def __init__(self, limits, now=time.perf_counter):
        self.limits = limits
        self.now = now
        self.used = 0.0
        self.own = 0.0
        self.first_bank = None
        self.bank = limits.bank_s
        self.target = limits.target_s
        self.last_call = limits.slow_fraction * limits.bank_s
        self.best_level = Level.FULL    # the arena can lower this to save time
        self.outside_rate = 0.0     # time per hand we can't control, as currently estimated
        self._hands_left = None     # the hand being played, and the readings when it began
        self._outside_then = 0.0
        self._own_then = 0.0
        self._allowance = 0.0
        self._reserve = 0.0         # the second allowance

    def sync(self, reported_bank):
        """Take in the time bank the engine just reported."""
        if not math.isfinite(reported_bank) or reported_bank <= 0:
            return
        if self.first_bank is None:
            self.first_bank = reported_bank
            # Never assume more time than the rules give, or than the engine gives.
            self.bank = min(self.limits.bank_s, reported_bank)
            self.target = min(self.limits.target_s, self.limits.target_fraction * self.bank)
            self.last_call = self.limits.slow_fraction * self.bank
        self.used = max(self.used, self.first_bank - reported_bank)

    def charge(self, seconds):
        """Add time spent inside our own code."""
        self.used += max(0.0, seconds)
        self.own += max(0.0, seconds)

    def _share(self, hands_left, limit=None):
        """Fair share of thinking time for one hand, once unavoidable time is set aside."""
        limit = self.target if limit is None else limit
        return max(0.0, limit - self.used - self.outside_rate * hands_left) / hands_left

    def _begin_hand(self, hands_left):
        outside = self.used - self.own
        first = self._hands_left is None
        if not first:
            # A moving average over roughly the last 25 hands: quick enough to notice that a
            # crowd has arrived or left, steady enough not to panic over a single stall.
            step = (outside - self._outside_then) / max(1, self._hands_left - hands_left)
            self.outside_rate += 0.04 * (step - self.outside_rate)

        def next_allowance(old, limit):
            share = self._share(hands_left, limit)
            most = self.limits.saved_hands * share
            kept = most if first else max(-most, old - (self.own - self._own_then))
            return min(most, kept + share)
        self._allowance = next_allowance(self._allowance, self.target)
        self._reserve = next_allowance(self._reserve, self.last_call)
        self._hands_left, self._outside_then, self._own_then = hands_left, outside, self.own

    def budget(self, hands_left):
        lim = self.limits
        hands_left = max(1, hands_left)
        if hands_left != self._hands_left:
            self._begin_hand(hands_left)

        # When time gets short we play on, with less and less effort, until the reserve is
        # reached. Folding earlier "to be safe" gains nothing: a hand folded by the engine for
        # lack of time costs the same as one we fold ourselves.
        usable = self.bank - min(lim.reserve_s, 0.1 * self.bank) - self.used
        if lim.timeout_loses_match:
            usable -= self.outside_rate * hands_left
        if usable <= 0:
            return Budget(Level.FALLBACK, 0.0, 0.0, self.now)

        spent = self.own - self._own_then
        in_hand = self._allowance - spent
        if in_hand > 0 and in_hand >= lim.full_from * self._share(hands_left):
            level = Level.FULL
        elif in_hand > 0:
            level = Level.REDUCED
        elif self._reserve - spent > 0:
            level = Level.MINIMAL
        else:
            level = Level.SIMPLE
        level = min(level, self.best_level)
        soft = min(lim.soft_cap_s, max(lim.minimal_soft_s, lim.soft_share * in_hand))
        # The last term matters near the end of a small bank: each hang uses only a
        # share of what is left, so even repeated hangs can't overshoot the reserve.
        hard = min(lim.hard_cap_share * lim.decision_s,
                   max(lim.hard_floor_s, lim.hard_multiple * soft),
                   lim.hard_fraction * usable)
        return Budget(level, min(soft, hard), hard, self.now)
