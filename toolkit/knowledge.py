"""What can we know about the opponent's hand in this kind of game?

The range tracker and the main strategy ask three questions: which hands may they hold, how good
is each of those, and what is our chance against each? This file answers them for games with
shared cards on the board, where a hand never changes. A game in which hands do change brings its
own answers in its variant module, with the same methods.
"""
import numpy as np

from toolkit.cards import FULL_DECK, to_mask
from toolkit.config import FULL_EFFORT
from toolkit.ranges import Range


def knowledge_for(variant, odds):
    return (variant.knowledge or BoardKnowledge)(variant, odds)


class BoardKnowledge:
    hands_change = False
    SAMPLE = 1000       # how many of their possible hands we follow if there are too many to list them all
    START_BOARD = None  # shared cards to reckon with before any are dealt, if not the usual number

    def __init__(self, variant, odds):
        self.variant, self.odds = variant, odds
        self.board_cards = self.START_BOARD or variant.board_cards      # at the end, as far as we know now
        self.effort = FULL_EFFORT   # how hard to work, set by the tracker at every look
        self.everyone = None        # every hand they could have been dealt, for comparison
        self._places, self._wins = {}, {}       # board -> (all hands, their values), for this hand
        odds.prepare_start(variant.hole_cards, self.board_cards, stored=variant.start_places)

    def start(self, obs):
        """A new hand: all hands they may hold."""
        self._places, self._wins = {}, {}
        self.everyone = Range.start(self.variant.hole_cards, FULL_DECK & ~to_mask(obs.hand), rng=self.odds.rng,
                                    sample=self.SAMPLE)
        return self.everyone

    def acted(self, obs, action):
        """What we really did, including special phases."""

    def dealt_again(self, obs):
        """If their hand has changed since the last look: the new hands they may hold with the weight
        of each, and a function that tells how good each of these players' hand was at an earlier
        event. None if nothing changed, as in every game where players keep their cards."""
        return None

    def narrow(self, ranges, obs):
        """Rule out hands that new cards on the board, or cards they showed us, make impossible."""
        gone, shown = to_mask(obs.board) | to_mask(obs.hand), to_mask(obs.opp_cards)
        return [r.without(gone).holding(shown) if shown else r.without(gone) for r in ranges]

    def possible(self, ranges, event, mine):
        """The ranges as they were possible at the time of an event."""
        return [r.without(to_mask(event.board) | mine) for r in ranges]

    def known(self, event):
        """Have we already worked out the places for the moment of this event?"""
        return to_mask(event.board) in self._places

    def places(self, hands, board, mine, effort=FULL_EFFORT):
        """How good each of these hands is on this board, among all hands that could have been
        dealt. Computed once per board and hand played; our own hand is ranked along with them."""
        if board not in self._places:
            crowd = self.everyone.without(board).hands
            crowd = np.insert(crowd, np.searchsorted(crowd, mine), mine)
            self._places[board] = crowd, self.odds.strengths(
                crowd, board, self.board_cards, known=mine, runouts=effort.runouts, max_s=effort.max_s)
        crowd, places = self._places[board]
        return places[np.searchsorted(crowd, hands)]

    def places_at(self, hands, event, mine, effort):
        return self.places(hands, to_mask(event.board), mine, effort)

    def places_now(self, hands, obs, effort):
        return self.places(hands, to_mask(obs.board), to_mask(obs.hand), effort)

    def place_shown(self, theirs, event):
        """They have shown their hand: how good was it at an earlier event?"""
        board = to_mask(event.board)
        crowd, places = self._places[board]
        at = min(int(np.searchsorted(crowd, theirs)), len(crowd) - 1)
        if crowd[at] == theirs or self.everyone.complete:
            return float(places[at])
        # With four private cards we only follow a sample of hands, and theirs is hardly ever in it.
        return float(self.odds.strengths(np.array([theirs], dtype=np.int64), board, self.board_cards,
                                         among=crowd, runouts=self.effort.runouts, max_s=self.effort.max_s)[0])

    def wins(self, opp, obs, effort):
        """Our chance to win against each hand of the range `opp`."""
        mine, board = to_mask(obs.hand), to_mask(obs.board)
        if board not in self._wins:
            crowd = self.everyone.without(board).hands
            self._wins[board] = crowd, self.odds.against_each(
                mine, board, crowd, self.board_cards, effort.win_runouts, effort.max_s)
        crowd, wins = self._wins[board]
        wins = wins[crowd.searchsorted(opp.hands)]
        # A few boards tell which hands are worse for us than others, but not the overall level.
        known = self.odds.table_fits(mine, board, self.board_cards)
        if effort is FULL_EFFORT and not known and len(obs.board) < self.board_cards - 1:
            exact = self.odds.equity(mine, board, opp, self.board_cards,
                                     max_s=effort.max_s, target=effort.target).value
            wins = (wins + exact - float(opp.weights @ wins)).clip(0.0, 1.0)
        return wins

    def own_place(self, obs):
        """How good our own hand is among all hands, in the measure used for theirs."""
        return float(self.places([to_mask(obs.hand)], to_mask(obs.board), to_mask(obs.hand))[0])

    def their_cards(self, obs):
        """How many private cards the opponent holds now."""
        return self.variant.hole_cards

    def final_board(self, obs):
        """How many shared cards there will be in the end. From the observation alone, because simple bots
        ask single questions without following the whole hand."""
        return self.variant.board_cards

    def rough(self, obs):
        """A quick and rough idea of how good our hand is, for very slow machines."""
        return self.odds.rough(to_mask(obs.hand), to_mask(obs.board), to_mask(obs.opp_cards),
                               self.their_cards(obs), self.final_board(obs))

    def simple(self, obs):
        """Our chance against a random hand, for simple bots that don't follow what the opponent may hold."""
        mine, board, shown = to_mask(obs.hand), to_mask(obs.board), to_mask(obs.opp_cards)
        others = Range.start(self.their_cards(obs), FULL_DECK & ~(mine | board), shown, self.odds.rng, sample=400, listed=2000)
        # Comparing hands is much more work if exactly two private cards must be used. A rough answer will do.
        target = 0.03 if self.variant.use_hole is None else 0.08
        return self.odds.equity(mine, board, others, self.final_board(obs), max_s=0.001, target=target).value
