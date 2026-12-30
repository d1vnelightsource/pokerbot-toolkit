"""Every competition limit and safety margin, in one place.

If ISTC publishes different numbers, this is the only file to change.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    # Rules of the match (last year's values).
    hands: int = 1000
    stack: int = 5000
    small_blind: int = 10
    big_blind: int = 20
    bank_s: float = 20.0        # total thinking time per match
    decision_s: float = 2.0     # limit for one decision
    # Last year, running out of time only folded the remaining hands. Set this to True if it
    # costs more than that: we then fold early on a hopelessly slow machine to finish in time.
    timeout_loses_match: bool = False
    # How ISTC ranks: by matches won (True) or by chips (False). True lets us fold a safe lead
    # home, which wins more matches and costs chips. Leave False until we know.
    ranking_by_wins: bool = False

    # Our own, stricter targets.
    promise_s: float = 12.0         # no match may take longer on a normal machine; the gate checks this
    target_s: float = 11.5          # so thinking is paced to finish by this
    target_fraction: float = 0.575  # used instead if the real bank is smaller than bank_s
    # On a machine so slow that even minimal effort takes longer than that, play on at minimal
    # effort, and use rules of thumb only as far as needed to finish inside this share of the bank.
    slow_fraction: float = 0.85
    reserve_s: float = 2.0          # never plan to touch the last part of the bank

    # Thinking time is an allowance. Every hand adds its fair share of what is left of the
    # target, thinking spends it, and the level follows from what is in hand.
    saved_hands: float = 6.0        # at most this many shares can be saved up (or owed)
    full_from: float = 0.5          # full effort needs this many shares; reduced needs more than 0
    soft_share: float = 0.5         # one decision may use this part of the allowance
    soft_cap_s: float = 0.100       # ... but never more than this
    minimal_soft_s: float = 0.001   # allowance at the MINIMAL level
    hard_multiple: float = 3.0      # hard stop, as a multiple of the soft allowance
    hard_floor_s: float = 0.100     # on a crowded machine a healthy bot can wait 50 ms for the processor
    hard_cap_share: float = 0.25    # hard stop is at most this share of decision_s
    hard_fraction: float = 0.05     # one decision can never use more than this share of what is left

    # After this many hard stops in a row, rest the strategy and play the fallback.
    breaker_after: int = 3
    breaker_hands: int = 25


LIMITS = Limits()


@dataclass(frozen=True)
class Effort:
    """How hard the odds engine works at one cost level."""
    runouts: int        # boards tried when ranking the opponent's hands; 0 = as they stand now
    win_runouts: int    # boards tried when computing our chance against each of their hands
    target: float       # stop sampling once the 95% error is below this
    max_s: float        # most time for one calculation


# A handful of runouts ranks hands worse than none at all (Stage 3), so it is many or zero.
FULL_EFFORT = Effort(runouts=16, win_runouts=48, target=0.01, max_s=0.004)
REDUCED_EFFORT = Effort(runouts=0, win_runouts=24, target=0.02, max_s=0.001)
MINIMAL_EFFORT = Effort(runouts=0, win_runouts=12, target=0.05, max_s=0.0003)
