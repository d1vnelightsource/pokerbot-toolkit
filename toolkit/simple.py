"""Rules of thumb, for a machine that is far too slow for real calculations.

Used for whole hands when we have fallen well behind on time (Level.SIMPLE). Plain but sound:
fold the share of hands that a balanced player folds for the price, bet the good ones, bluff a
little. Playing like this beats running out of time and folding everything.
"""
from toolkit.actions import CALL, CHECK, FOLD, raise_to

CAUTION = 0.05          # people bet too rarely as a bluff, so fold a little more than balanced
BET_FROM, OPEN_FROM = 0.65, 0.40
RAISE_FROM, RAISE_AGAIN_FROM = 0.90, 0.97
BLUFF_BELOW, BLUFF_CHANCE = 0.30, 0.12


def rule_of_thumb(obs, place, variant, rng):
    """`place`: how good our hand is among all hands, from 0 to 1."""
    first = variant.first_round(obs.street)
    blind = variant.limits.big_blind

    def push(share):
        to = obs.opp_wager + max(blind, int(share * (obs.pot + obs.to_call)))
        return raise_to(min(obs.raise_max, max(obs.raise_min, to)))

    can_raise = "raise" in obs.kinds
    if obs.to_call == 0:
        bluff = place < BLUFF_BELOW and rng.random() < BLUFF_CHANCE
        return push(0.6) if can_raise and (place >= BET_FROM or bluff) else CHECK
    if first and obs.opp_wager <= blind:                    # we open as small blind
        if can_raise and place >= OPEN_FROM:
            return push(1.0)
        return CALL if place >= 0.1 else FOLD
    raised_before = obs.my_wager > (blind if first else 0)
    if can_raise and place >= (RAISE_AGAIN_FROM if raised_before else RAISE_FROM):
        return push(0.8)
    price = obs.to_call / obs.pot                           # also the share of hands to fold
    return CALL if place >= price + CAUTION * (1 - price) else FOLD
