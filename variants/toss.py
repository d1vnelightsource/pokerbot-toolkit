"""Toss (MIT Pokerbots 2026): three private cards each, one of which every player throws onto the board.

After the first betting round two shared cards are dealt. Then the big blind throws one private card
onto the board, face up. The small blind sees it and does the same. Betting, turn, betting, river,
betting. The best five of the two private and six shared cards win.

The board lists the flop, the big blind's card, the small blind's card, the turn, the river.

A thrown card still counts for its owner, because it lies on the board. So we lose nothing by throwing
any of our cards. All that matters is how much it helps the opponent.
"""
import base64
import functools
import zlib

import numpy as np

from toolkit.actions import Action, whole_chips
from toolkit.cards import FULL_DECK, card_bits, to_mask
from toolkit.cardsets import cards_of
from toolkit.evaluator import evaluate, evaluate_all
from toolkit.knowledge import BoardKnowledge
from toolkit.odds import spread_runouts
from toolkit.ranges import Range
from variants.base import SpecialPlay, Variant
from variants.toss_chances import TOSS_CHANCES
from variants.toss_data import TOSS_HELP
from variants.toss_solution import TOSS_SOLUTION
from variants.toss_worth import TOSS_WORTH


def card_numbers(cards):
    """Text cards to numbers 0 to 51, in the same order."""
    return np.array([to_mask([c]).bit_length() - 1 for c in cards], dtype=np.int64)


def thrown_by(board, big_blind):
    """The card that the big blind (or the small blind) has thrown onto this board, if any."""
    at = 2 if big_blind else 3
    return board[at] if len(board) > at else None


@functools.lru_cache(maxsize=1)
def help_table():
    """Made by solver/toss.py. Unpacked once, however many matches this process plays."""
    data = zlib.decompress(base64.b85decode(TOSS_HELP))
    return np.frombuffer(data, dtype="<u2").reshape(13, 13, 2, 13, 3) / 65535.0


def helps(flop, cards):
    """How much each of these cards would help a random opponent, on this flop of two cards."""
    high, low = sorted((int(c) for c in flop), key=lambda c: -(c % 13))
    suit = cards // 13
    which = np.where(suit == high // 13, 0, np.where(suit == low // 13, 1, 2))
    return help_table()[high % 13, low % 13, int(high // 13 == low // 13), cards % 13, which]


class Tosser(SpecialPlay):
    """Which card to throw: the one that leaves us the best chance to win. We try all three against the
    hands they may hold, on the same random turns and rivers."""

    RUNOUTS = 24

    def __init__(self, variant):
        super().__init__(variant)
        self.rng = np.random.default_rng(7)

    def act(self, obs, kind, equity, theirs=None):
        ours, flop = card_numbers(obs.hand), card_numbers(obs.board[:2])
        help_ = helps(flop, ours)
        if theirs is None:              # simple bots: by the table, some with errors, some just the lowest card
            if self.sloppy >= 0.1:
                return Action("toss", int((ours % 13 + help_).argmin()))
            return Action("toss", int((help_ + self.sloppy * self.rng.standard_normal(3)).argmin()))
        chances = self.chances(obs, ours, flop, theirs)
        return Action("toss", int((chances - 1e-3 * help_).argmax()))

    def chances(self, obs, ours, flop, theirs):
        """Our chance to win after throwing each of our three cards."""
        mine, board, hands = to_mask(obs.hand), to_mask(obs.board), theirs.hands
        runouts = spread_runouts(self.rng, card_bits(FULL_DECK & ~(mine | board)), 2, self.RUNOUTS)
        if obs.is_bb:                   # they will throw one, too, and it will count for us
            cards = cards_of(hands, 3)
            throw = 1 << cards[np.arange(len(cards)), helps(flop, cards).argmin(axis=1)]
            kinds, which = np.unique(throw, return_inverse=True)
            me = evaluate(mine | board | runouts[:, None] | kinds[None, :])[:, which]
        else:
            me = evaluate(mine | board | runouts)[:, None]
        weights = ((hands[None, :] & runouts[:, None]) == 0) * theirs.weights
        found = []
        for card in ours:
            them = evaluate_all(hands, board | runouts | 1 << int(card))
            found.append((((them < me) + 0.5 * (them == me)) * weights).sum() / max(weights.sum(), 1e-12))
        return np.array(found)


class TossKnowledge(BoardKnowledge):
    """First they hold three cards, and we follow a sample of hands. After their throw they hold two, and
    we list all of them. What they threw tells us about what they kept: usually more useful cards."""

    hands_change = True
    START_BOARD = 5             # everyone ends with three cards of their own and five others
    SOFT = 0.03                 # difference in usefulness by which their choice typically differs from ours
    THROWS_TRUSTED = 0.85       # how far we believe that they choose sensibly at all

    def start(self, obs):
        self._places, self._wins = {}, {}
        self.board_cards, self._their_card = self.START_BOARD, 0
        self.everyone = Range.sampled(3, FULL_DECK & ~to_mask(obs.hand), rng=self.odds.rng, sample=self.SAMPLE)
        return self.everyone

    def their_cards(self, obs):
        return 2 if thrown_by(obs.board, not obs.is_bb) else 3

    def final_board(self, obs):
        return self.variant.board_cards if len(obs.board) > 2 else self.START_BOARD

    def dealt_again(self, obs):
        """They have thrown a card: list the two they may have kept."""
        card = thrown_by(obs.board, not obs.is_bb)
        if self._their_card or not card:
            return None
        self._their_card, self.board_cards = to_mask([card]), self.variant.board_cards
        self.everyone = Range.start(2, FULL_DECK & ~to_mask(obs.hand))
        hands = self.everyone.without(to_mask(obs.board)).hands
        three = hands | self._their_card
        chance = self._would_throw(cards_of(three, 3), card_numbers([card])[0], card_numbers(obs.board[:2]))
        fresh = Range(hands, chance / chance.sum())
        return fresh, lambda event: self.odds.strengths(three, 0, self.START_BOARD)

    def _would_throw(self, hands, card, flop):
        """How likely is someone with each of these three-card hands to throw this card?"""
        values = helps(flop, hands)
        odds = np.exp((values.min(axis=1, keepdims=True) - values) / self.SOFT)
        chance = (odds * (hands == card)).sum(axis=1) / odds.sum(axis=1)
        return self.THROWS_TRUSTED * chance + (1 - self.THROWS_TRUSTED) / 3

    def place_shown(self, theirs, event):
        if self.variant.first_round(event.street):
            return float(self.odds.strengths(np.array([theirs | self._their_card]), 0, self.START_BOARD)[0])
        return super().place_shown(theirs, event)

    # While cards are thrown nobody bets, so these are not needed then.
    def places_now(self, hands, obs, effort):
        return np.full(len(hands), 0.5) if obs.street == "toss" else super().places_now(hands, obs, effort)

    def wins(self, opp, obs, effort):
        return np.full(len(opp), 0.5) if obs.street == "toss" else super().wins(opp, obs, effort)


class Toss(Variant):
    name = "toss"
    hole_cards, board_cards = 3, 6
    special_classes = {"toss": "ActionToss"}
    special_play, knowledge = Tosser, TossKnowledge
    solution, worth, start_chances = TOSS_SOLUTION, TOSS_WORTH, TOSS_CHANCES

    def hand_size(self, street):
        return 3 if street in ("pre-flop", "toss") else 2

    def default_special(self, obs, kind):
        return Action("toss", 0)

    def fix_special(self, obs, action):
        """The position of a card in our hand: 0, 1 or 2."""
        index = whole_chips(action.value)
        return Action("toss", index) if index in (0, 1, 2) else None

    def opp_cards(self, state):
        return state.opp_revealed_cards         # only filled in at a showdown
