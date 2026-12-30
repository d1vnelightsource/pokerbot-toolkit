"""The end of a match, when only winning it counts and not by how much.

Switched on by Limits.ranking_by_wins. Must stay off if ISTC ranks by chips: folding a safe
lead home gives away chips on purpose. Between two otherwise equal bots, the one with the lock
won 84% of 80 matches and lost 7 chips a hand.

Tried and dropped: a price on risk that depends on the score and the hands left. On top of
the lock it won 45% of 100 matches, so it added nothing.
"""


def cost_of_giving_up(limits, hands, big_blind_first):
    """The most we can lose in this many hands if we only check when it is free and fold
    otherwise: our blinds. Seats alternate from hand to hand."""
    first, second = (hands + 1) // 2, hands // 2
    big = first if big_blind_first else second
    return big * limits.big_blind + (hands - big) * limits.small_blind


def lead_is_safe(obs, limits):
    """Do we win the match even if we give up every hand from here on, including this one?"""
    invested = limits.stack - obs.my_stack
    rest = cost_of_giving_up(limits, obs.hands_left - 1, big_blind_first=not obs.is_bb)
    return obs.bankroll - invested - rest > 0
