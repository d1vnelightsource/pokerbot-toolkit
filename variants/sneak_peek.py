"""Sneak Peek Hold'em (2026 prelims): Hold'em plus a sealed-bid auction on the flop.

The higher bidder sees one of the opponent's cards and pays the LOWER bid into the pot.
Everything about the auction is in this file: the rules, and how we bid.
"""
from toolkit.actions import Action, whole_chips
from variants.base import SpecialPlay
from variants.holdem import Holdem


class Auctioneer(SpecialPlay):
    """What to bid.

    The price goes into the pot, so it is cheap for the player who is likely to win the pot.
    A trial with random bids (22,000 auctions against our rival population) showed that a card
    is worth most to strong hands, which can then bet with confidence, and little to weak ones.
    """

    # Our bid as a share of the pot, for some equities; in between, a straight line.
    SHARES = ((0.0, 0.10), (0.30, 0.25), (0.45, 0.80), (0.60, 1.30), (0.80, 2.20), (1.0, 2.50))
    STEP = 1.6                  # how fast we push up the price against someone who always outbids us

    def __init__(self, variant):
        super().__init__(variant)
        self.push = 1.0
        self._asked = None      # (observation, bid, normal bid) of the auction not yet settled

    def act(self, obs, kind, equity, theirs=None):
        normal = obs.pot * self._share(equity)
        # The loser's bid is what the winner pays into a pot we share. Against a serial
        # overbidder the best bid is just below theirs, and at most their stack less one.
        bid = int(min(normal * self.push, obs.my_stack, max(0, obs.opp_stack - 1)))
        self._asked = obs, bid, normal
        return Action("bid", bid)

    def _share(self, equity):
        for (e0, s0), (e1, s1) in zip(self.SHARES, self.SHARES[1:]):
            if equity <= e1:
                return s0 + (s1 - s0) * (equity - e0) / (e1 - e0)
        return self.SHARES[-1][1]

    def saw(self, obs):
        if self._asked is None or obs.street == self._asked[0].street:
            return
        before, bid, normal = self._asked
        self._asked = None
        if obs.hand_num != before.hand_num:
            return                                  # we never learned how that auction ended
        if obs.opp_cards or obs.my_stack + obs.my_wager < before.my_stack:      # we saw a card
            price = before.my_stack - obs.my_stack - obs.my_wager
            # Paid more than the card was worth: they are not the overbidder we took them for.
            self.push = 1.0 if price > normal else max(1.0, self.push / self.STEP)
        elif bid > 0:
            self.push = min(self.push * self.STEP, 1000.0)


class SneakPeek(Holdem):
    name = "sneak_peek"
    special_classes = {"bid": "ActionBid"}
    special_play = Auctioneer

    def default_special(self, obs, kind):
        return Action("bid", 0)

    def fix_special(self, obs, action):
        amount = whole_chips(action.value)
        if amount is None:
            return None
        return Action("bid", max(0, min(amount, obs.my_stack)))

    def opp_cards(self, state):
        return state.opp_revealed_cards
