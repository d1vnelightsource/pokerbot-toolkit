"""Actions and observations in our own neutral form.

Strategies never see the organisers' classes, so a change in their API only
touches this file and the variant module.
"""
import math
from collections import namedtuple
from dataclasses import dataclass

Action = namedtuple("Action", ["kind", "value"], defaults=[None])

FOLD = Action("fold")
CHECK = Action("check")
CALL = Action("call")


def raise_to(amount):
    """Bet or raise so that our wager this street becomes `amount`."""
    return Action("raise", amount)


def whole_chips(value):
    """A chip amount as an int, rounded down. None if it isn't a usable number."""
    if isinstance(value, (bool, str, bytes)):
        return None
    if isinstance(value, int):
        return value
    try:
        number = float(value)
        return int(number) if math.isfinite(number) else None
    except (TypeError, ValueError, OverflowError):
        return None


# Our name for each action class that every variant shares.
STANDARD_CLASSES = {
    "fold": "ActionFold",
    "check": "ActionCheck",
    "call": "ActionCall",
    "raise": "ActionRaise",
}


@dataclass(frozen=True)
class Obs:
    """Everything a strategy may know at one moment. Frozen, so it can't be corrupted."""
    street: str
    hand: tuple
    board: tuple
    opp_cards: tuple        # opponent cards we are allowed to have seen
    my_stack: int
    opp_stack: int
    my_wager: int           # chips put in on this street
    opp_wager: int
    pot: int
    to_call: int
    is_bb: bool
    kinds: frozenset        # legal action kinds
    raise_min: int
    raise_max: int
    hand_num: int           # 1-based
    hands_left: int         # including this one
    bankroll: int
    time_bank: float
    payoff: int             # non-zero only when the hand is over
    terminal: bool
