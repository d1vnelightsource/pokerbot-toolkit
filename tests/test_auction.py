"""How we bid in the auction of the 2026 prelims."""
from dataclasses import replace

import pytest

from tests.test_strategy import spot
from toolkit.config import LIMITS
from variants.base import SpecialPlay, Variant
from variants.sneak_peek import Auctioneer, SneakPeek

V = SneakPeek(LIMITS)
BEFORE = replace(spot("auction", pot=100, mine=4950, theirs=4950), kinds=frozenset({"bid"}))


def after(paid, sees):
    """What we see once the auction is settled."""
    return replace(BEFORE, street="flop", my_stack=BEFORE.my_stack - paid, pot=100 + 2 * paid,
                   opp_cards=("Kh",) if sees else (), kinds=frozenset({"check", "raise"}))


def test_the_variant_brings_its_own_play():
    assert isinstance(V.special_play(V), Auctioneer)
    plain = Variant(LIMITS)
    assert type(plain.special_play(plain)) is SpecialPlay


def test_better_hands_bid_more_and_never_more_than_allowed():
    bids = [Auctioneer(V).act(BEFORE, "bid", e / 20).value for e in range(21)]
    assert bids == sorted(bids) and bids[0] < 0.2 * 100 < 100 < bids[-1]
    for mine, theirs in ((0, 4000), (4000, 0), (30, 4000), (4000, 30), (1, 1)):
        a = Auctioneer(V)
        a.push = 1000.0
        bid = a.act(replace(BEFORE, my_stack=mine, opp_stack=theirs), "bid", 0.9).value
        assert 0 <= bid <= mine and bid <= max(0, theirs - 1)


def test_a_serial_overbidder_is_made_to_pay():
    """If they always outbid us, their price is our bid: push it up."""
    a, bids = Auctioneer(V), []
    for _ in range(12):
        bids.append(a.act(BEFORE, "bid", 0.5).value)
        a.saw(after(paid=0, sees=False))
    assert bids[0] < 150 and bids == sorted(bids) and bids[-1] > 1500


def test_pushing_stops_as_soon_as_it_costs_us():
    a = Auctioneer(V)
    for _ in range(8):
        a.act(BEFORE, "bid", 0.5)
        a.saw(after(paid=0, sees=False))
    a.act(BEFORE, "bid", 0.5)
    a.saw(after(paid=900, sees=True))           # this time they bid less and we paid far too much
    assert a.push == 1.0


def test_winning_cheaply_lowers_the_push_step_by_step():
    a = Auctioneer(V)
    a.push = 10.0
    a.act(BEFORE, "bid", 0.5)
    a.saw(after(paid=5, sees=True))
    assert 1.0 <= a.push < 10.0


def test_an_unfinished_auction_is_not_counted_twice():
    a = Auctioneer(V)
    a.act(BEFORE, "bid", 0.5)
    a.saw(BEFORE)                               # still bidding: nothing known yet
    assert a.push == 1.0
    a.saw(after(paid=0, sees=False))
    pushed = a.push
    a.saw(after(paid=0, sees=False))
    assert a.push == pushed > 1.0
    a.act(BEFORE, "bid", 0.5)
    a.saw(replace(after(paid=0, sees=False), hand_num=2))       # a new hand says nothing about it
    assert a.push == pushed
