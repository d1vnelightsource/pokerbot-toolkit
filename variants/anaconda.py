"""Anaconda Hold'em (2026 finals): seven private cards each, no shared cards.

Before each of the three betting rounds both players give the other some cards: three, then
two, then one. The best five of the seven cards win.

Two facts decide how to play it. No new cards appear after the deal, so once three cards have
changed hands we know ten of the fourteen cards in play and only four of theirs are hidden.
And most cards that come back later are the ones we gave away ourselves.
"""
import base64
import functools
import io
import itertools
import zlib

import numpy as np

from toolkit.actions import Action
from toolkit.cards import FULL_DECK, card_bits, to_mask
from toolkit.cardsets import cards_of, masks, number, spread
from toolkit.config import FULL_EFFORT, REDUCED_EFFORT
from toolkit.evaluator import evaluate
from toolkit.ranges import Range
from variants.anaconda_data import EXCHANGE
from variants.anaconda_solution import ANACONDA_SOLUTION
from variants.anaconda_worth import ANACONDA_WORTH
from variants.base import SpecialPlay, Variant

GIVE = {"TriplePass": 3, "DoublePass": 2, "SinglePass": 1}
DONE = {"TriplePass": 0, "Betting#1": 1, "DoublePass": 1, "Betting#2": 2, "SinglePass": 2, "Betting#3": 3}
KEPT = {give: np.array(list(itertools.combinations(range(7), 7 - give))) for give in (3, 2, 1)}     # positions
GIVEN = {give: np.array([[i for i in range(7) if i not in kept] for kept in KEPT[give]]) for give in (3, 2, 1)}


def merged(a, b):
    """Two groups of cards [n, k] as one, in ascending order."""
    return np.sort(np.concatenate([a, b], axis=1), axis=1)


class ExchangeTables:
    """What every way to split seven cards is worth, solved offline by tools/solve_exchange.py.
    Hands are card indices in ascending order, [n, 7]."""

    def __init__(self, text=EXCHANGE):
        with np.load(io.BytesIO(zlib.decompress(base64.b64decode(text)))) as data:
            self.keep = {3: spread(data["four"] / 255.0, 4), 2: spread(data["five"] / 255.0, 5)}
            self.help = {3: spread(data["help3"], 3), 2: spread(data["help2"], 2)}
            self.typical = {1: data["first"], 2: data["second"], 3: data["last"]}

    def values(self, hands, give):
        """The value of every split [hand, choice]."""
        if give == 1:       # what the other six are worth now; of equals, give away the lowest
            away = hands[:, GIVEN[1][:, 0]]
            return evaluate(masks(hands)[:, None] ^ (np.int64(1) << away)) - (away % 13) * 0.01
        return (self.keep[give].take(number(hands[:, KEPT[give]]))
                - self.help[give].take(number(hands[:, GIVEN[give]])))

    def split(self, hands, give):
        """The best split of each hand: (cards kept, cards given)."""
        best, rows = self.values(hands, give).argmax(axis=1), np.arange(len(hands))[:, None]
        return hands[rows, KEPT[give][best]], hands[rows, GIVEN[give][best]]

    def play_on(self, ours, theirs, give):
        """Both sides play the remaining exchanges by these tables, the next one of `give` cards.
        Our result for every pair of hands: 1 for a win, 0.5 for a tie."""
        for step in range(give, 0, -1):
            (a, x), (b, y) = self.split(ours, step), self.split(theirs, step)
            ours, theirs = merged(a, y), merged(b, x)
        us, them = evaluate(masks(ours)), evaluate(masks(theirs))
        return (us > them) + 0.5 * (us == them)

    def place(self, hands, rounds_done):
        """How good hands are among typical hands at this point, from 0 to 1."""
        strength = self.values(hands, 2).max(axis=1) if rounds_done == 1 else evaluate(masks(hands))
        typical = self.typical[rounds_done]
        return (np.searchsorted(typical, strength, "left") + np.searchsorted(typical, strength, "right")) / (2 * len(typical))


@functools.lru_cache(maxsize=1)
def exchange_tables():
    """Unpacked once, however many matches this process plays."""
    return ExchangeTables()


class Exchanger(SpecialPlay):
    """Which cards to give away. The first time from the tables. Later we look ahead: for every
    choice, both sides play on against each hand they may hold, and we count the wins."""

    HANDS = 80
    AHEAD = True

    def __init__(self, variant):
        super().__init__(variant)
        self.rng = np.random.default_rng(1)

    def act(self, obs, kind, equity, theirs=None):
        give, tables = GIVE[obs.street], self.variant.tables
        ours = np.sort(card_indices(obs.hand))
        if give == 3 or theirs is None or not len(theirs) or not self.AHEAD:
            values = tables.values(ours[None], give)[0]
            if give == 1:
                values = np.searchsorted(tables.typical[3], values) / 100.0 + values * 1e-12
            choice = int((values + self.sloppy * self.rng.standard_normal(len(values))).argmax())
        else:
            likely = np.argsort(-theirs.weights, kind="stable")[:self.HANDS]
            hands, weights = cards_of(theirs.hands[likely], 7), theirs.weights[likely]
            kept, gift = tables.split(hands, give)
            choices, n = len(KEPT[give]), len(hands)
            a = merged(np.repeat(ours[KEPT[give]], n, axis=0), np.tile(gift, (choices, 1)))
            b = merged(np.tile(kept, (choices, 1)), np.repeat(ours[GIVEN[give]], n, axis=0))
            wins = tables.play_on(a, b, give - 1).reshape(choices, n) @ weights
            # Many choices often come out equal. Then the tables decide.
            choice = int((wins + 1e-3 * _scaled(tables.values(ours[None], give)[0])).argmax())
        away = set(ours[GIVEN[give][choice]].tolist())
        return Action("pass", tuple(i for i, c in enumerate(card_indices(obs.hand)) if c in away))


def _scaled(x):
    return (x - x.min()) / max(x.max() - x.min(), 1e-9)


def card_indices(cards):
    """Text cards to indices, in the same order."""
    return np.array([to_mask([c]).bit_length() - 1 for c in cards])


class AnacondaKnowledge:
    """Their hand: four cards we have never seen, and the cards we gave them. We sample the four and
    ask of every sample: would someone with these cards have passed what we received?"""

    hands_change = True
    HANDS = {FULL_EFFORT: 300, REDUCED_EFFORT: 200}
    FEWEST = 120
    SOFT = 0.03                 # value of a choice by which their passing typically differs from ours
    PASSES_TRUSTED = 0.85       # how far we believe that they pass at all sensibly

    def __init__(self, variant, odds):
        self.variant, self.rng, self.tables = variant, odds.rng, variant.tables
        self.everyone = None
        self.start(None)

    def start(self, obs):
        self._ours = []         # our hand after 0, 1, 2 and 3 exchanges, as card sets
        self._then = {}         # after how many exchanges -> their hands then, for every sample
        self._place, self._wins = {}, {}
        self.effort = FULL_EFFORT
        if obs is None:
            return None
        self._ours = [to_mask(obs.hand)]
        unseen = card_bits(FULL_DECK & ~self._ours[0])      # only a stand-in until the first exchange
        some = unseen[self.rng.random((40, len(unseen))).argpartition(7, axis=1)[:, :7]].sum(axis=1)
        self.everyone = Range(some, np.full(40, 1 / 40), complete=False)
        return self.everyone

    def acted(self, obs, action):
        pass

    def dealt_again(self, obs):
        """After an exchange: a new sample of what they may hold now."""
        done, now = DONE.get(obs.street, 0), to_mask(obs.hand)
        if obs.terminal or done < len(self._ours):
            return None
        self._ours.append(now)
        self._sample(done)
        return self.everyone, lambda event: self.places_at(None, event, 0, None)

    def _sample(self, done):
        ours = self._ours
        gave = [ours[k] & ~ours[k + 1] for k in range(done)]
        got = [ours[k + 1] & ~ours[k] for k in range(done)]
        # Cards they passed later that they did not have from us were among their four.
        seen, certain, from_us = ours[0] | got[0], 0, gave[0]
        for received, given in zip(got[1:], gave[1:]):
            seen |= received
            certain |= received & ~from_us
            from_us = (from_us & ~received) | given
        count = max(self.FEWEST, self.HANDS.get(self.effort, self.FEWEST))
        unseen, open_places = card_bits(FULL_DECK & ~seen), 4 - certain.bit_count()
        if open_places < 0:                                 # can't happen if everybody follows the rules
            certain, open_places = 0, 4
        if open_places:
            four = unseen[self.rng.random((2 * count, len(unseen))).argpartition(open_places, axis=1)[:, :open_places]]
            four = four.sum(axis=1) | certain
        else:
            four = np.array([certain], dtype=np.int64)
        weights, then = np.ones(len(four)), {}
        hand = four | got[0]
        for k in range(done):
            weights = weights * self._would_pass(hand, got[k], 3 - k)
            hand = (hand & ~got[k]) | gave[k]
            then[k + 1] = hand
        best = np.argsort(-weights, kind="stable")[:count]
        self._then = {k: cards_of(h[best], 7) for k, h in then.items()}
        self._place, self._wins = {}, {}
        self.everyone = Range(hand[best], weights[best] / weights[best].sum(), complete=False)

    def _would_pass(self, hands, gift, give):
        """How likely is someone with each of these hands to give away exactly these cards?"""
        cards = cards_of(hands, 7)
        values = self.tables.values(cards, give)
        if give == 1:                                       # compare hand ranks as shares of all hands
            values = np.searchsorted(self.tables.typical[3], values) / 100.0 + values * 1e-12
        chosen = masks(cards[:, GIVEN[give]]) == gift
        odds = np.exp((values - values.max(axis=1, keepdims=True)) / self.SOFT)
        chance = (odds * chosen).sum(axis=1) / odds.sum(axis=1)
        return self.PASSES_TRUSTED * chance + (1 - self.PASSES_TRUSTED) / len(KEPT[give])

    # --- the questions of the tracker and the strategy --------------------------------------------------
    def narrow(self, ranges, obs):
        return ranges

    def possible(self, ranges, event, mine):
        return ranges

    def known(self, event):
        return DONE[event.street] in self._then

    def places_at(self, hands, event, mine, effort):
        done = DONE[event.street]
        if done not in self._place:
            self._place[done] = self.tables.place(self._then[done], done)
        return self._place[done]

    def places_now(self, hands, obs, effort):
        done = DONE[obs.street]
        if done not in self._then:
            return np.full(len(hands), 0.5)
        if done not in self._place:
            self._place[done] = self.tables.place(self._then[done], done)
        return self._place[done]

    def place_shown(self, theirs, event):
        """Undo the later exchanges to see what they held at the time."""
        done = DONE[event.street]
        for k in range(len(self._ours) - 1, done, -1):
            gave, got = self._ours[k - 1] & ~self._ours[k], self._ours[k] & ~self._ours[k - 1]
            theirs = (theirs & ~gave) | got
        return float(self.tables.place(cards_of(np.array([theirs]), 7), done)[0])

    def wins(self, opp, obs, effort):
        """Our chance against each hand, if both play the remaining exchanges by the tables."""
        done = DONE[obs.street]
        if done not in self._then:
            return np.full(len(opp.hands), 0.5)
        if done not in self._wins:
            theirs = self._then[done]
            ours = np.repeat(np.sort(card_indices(obs.hand))[None], len(theirs), axis=0)
            self._wins[done] = self.tables.play_on(ours, theirs, 3 - done)
        return self._wins[done]

    def own_place(self, obs):
        return self.rough(obs)

    def simple(self, obs):
        return self.rough(obs)

    def rough(self, obs):
        done = max(1, DONE[obs.street])
        return float(self.tables.place(np.sort(card_indices(obs.hand))[None], done)[0])


class Anaconda(Variant):
    name = "anaconda"
    hole_cards, board_cards = 7, 0
    first_street = "Betting#1"
    rounds = ("Betting#1", "Betting#2", "Betting#3")
    special_classes = {"pass": "ActionPass"}
    special_play = Exchanger
    knowledge = AnacondaKnowledge
    solution, worth = ANACONDA_SOLUTION, ANACONDA_WORTH
    limp_reopens = True

    def __init__(self, limits):
        super().__init__(limits)
        self.tables = exchange_tables()

    def kinds(self, state):
        """After a limp and a check, this engine gives the small blind one more turn, which the
        written rules don't mention. We only check there, never raise."""
        found = super().kinds(state)
        extra_turn = self.first_round(state.street) and not state.is_bb and state.cost_to_call <= 0
        return found - {"raise"} if extra_turn else found

    def default_special(self, obs, kind):
        return Action("pass", tuple(range(GIVE[obs.street])))

    def fix_special(self, obs, action):
        """Positions in our hand, 0 to 6: the right number of them, all different."""
        try:
            chosen = tuple(int(i) for i in action.value)
        except (TypeError, ValueError):
            return None
        if len(chosen) != GIVE[obs.street] or len(set(chosen)) != len(chosen) or not set(chosen) <= set(range(7)):
            return None
        return Action("pass", chosen)

    def opp_cards(self, state):
        return getattr(state, "opp_hand", ())       # only filled in at a showdown
