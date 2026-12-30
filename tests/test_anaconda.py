"""Anaconda: card exchanges, and what we know about the opponent's hand after them."""
import random
from math import comb
from types import SimpleNamespace

import numpy as np
import pytest

from tests.helpers import Stage
from toolkit.actions import Action
from toolkit.cards import to_mask
from toolkit.cardsets import cards_of, masks, number, patterns, spread
from toolkit.config import FULL_EFFORT, LIMITS
from toolkit.odds import OddsEngine
from toolkit.ranges import Range
from variants.anaconda import DONE, GIVE, GIVEN, Anaconda, AnacondaKnowledge, card_indices

V = Anaconda(LIMITS)
STREETS = ("Betting#1", "DoublePass", "Betting#2", "SinglePass", "Betting#3")


@pytest.fixture(scope="module")
def game():
    return Stage("anaconda")


# --- card sets ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("count, kinds", [(2, 169), (3, 1755), (4, 16432)])
def test_patterns_and_numbers(count, kinds):
    examples = patterns(count)
    assert len(examples) == kinds                       # the known number of suit-free patterns
    rng = np.random.default_rng(1)
    some = np.sort(np.array([rng.permutation(52)[:count] for _ in range(3000)]), axis=1)
    assert (masks(cards_of(masks(some), count)) == masks(some)).all()
    assert number(some).max() < comb(52, count) and len(set(number(some))) == len(set(map(tuple, some)))
    table = spread(np.arange(kinds) + 1.0, count)
    assert (table > 0).all()                            # every set of cards belongs to a pattern
    swapped = np.sort((some + 13) % 52, axis=1)         # other suits, same pattern
    assert (table[number(some)] == table[number(swapped)]).all()


# --- a simulated hand, with both players' cards known ---------------------------------------------------

def deal(rng):
    return [np.sort(np.array(x)) for x in np.split(np.array(rng.sample(range(52), 14)), 2)]


def text(cards):
    return tuple("23456789TJQKA"[c % 13] + "cdhs"[c // 13] for c in cards)


def play(rng, sensible=True):
    """Yields (street, our cards, their cards) for a whole hand in which both pass cards."""
    hands = deal(rng)
    yield "TriplePass", *hands
    for give, streets in ((3, ("Betting#1", "DoublePass")), (2, ("Betting#2", "SinglePass")), (1, ("Betting#3",))):
        gifts = []
        for cards in hands:
            if sensible:
                gifts.append(V.tables.split(cards[None], give)[1][0])
            else:
                gifts.append(np.array(rng.sample(cards.tolist(), give)))
        hands = [np.sort(np.concatenate([np.setdiff1d(hands[i], gifts[i]), gifts[1 - i]])) for i in (0, 1)]
        for street in streets:
            yield street, *hands


def look(street, cards, hand_num=1, terminal=False):
    return SimpleNamespace(street=street, hand=text(cards), board=(), hand_num=hand_num, terminal=terminal)


@pytest.mark.parametrize("sensible", [True, False])
def test_what_we_claim_to_know_is_always_true(sensible):
    """However they pass: every sampled hand has seven cards, contains every card we are certain about,
    none that we hold, and the certain cards really are in their hand."""
    rng, knowledge = random.Random(3), AnacondaKnowledge(V, OddsEngine(seed=1))
    for hand in range(150):
        for street, ours, theirs in play(rng, sensible):
            obs = look(street, ours)
            if street == "TriplePass":
                knowledge.start(obs)
                continue
            again = knowledge.dealt_again(obs)
            assert (again is not None) == street.startswith("Betting")
            sample, truth = knowledge.everyone.hands, int(masks(theirs))
            assert all(int(h).bit_count() == 7 for h in sample[:20]) and not (sample & to_mask(obs.hand)).any()
            certain = int(np.bitwise_and.reduce(sample))
            if len(sample) > 30:
                assert certain & ~truth == 0 and certain.bit_count() >= 1
            assert knowledge.everyone.weights.sum() == pytest.approx(1.0)


def test_our_chance_is_estimated_well():
    """Against someone who passes sensibly, the predicted chance must match the results."""
    rng, knowledge = random.Random(5), AnacondaKnowledge(V, OddsEngine(seed=1))
    said, happened = {1: [], 2: [], 3: []}, []
    for hand in range(900):
        for street, ours, theirs in play(rng):
            obs = look(street, ours)
            if street == "TriplePass":
                knowledge.start(obs)
            elif street.startswith("Betting"):
                knowledge.dealt_again(obs)
                opp = knowledge.everyone
                said[DONE[street]].append(float(knowledge.wins(opp, obs, FULL_EFFORT) @ opp.weights))
        happened.append(V.tables.play_on(ours[None], theirs[None], 0)[0])
    happened = np.array(happened)
    for done, guess in said.items():
        guess = np.array(guess)
        # 0.25 is a coin toss. After the first exchange four hidden cards still decide a lot.
        assert np.mean((guess - happened) ** 2) < {1: 0.215, 2: 0.185, 3: 0.170}[done]
        assert abs(guess.mean() - happened.mean()) < 0.06
        sure = guess > 0.8
        assert happened[sure].mean() > 0.75 and happened[guess < 0.2].mean() < 0.25


def test_a_shown_hand_is_traced_back_through_the_exchanges():
    rng, knowledge = random.Random(7), AnacondaKnowledge(V, OddsEngine(seed=1))
    for _ in range(40):
        held = {}
        for street, ours, theirs in play(rng):
            if street == "TriplePass":
                knowledge.start(look(street, ours))
            else:
                knowledge.dealt_again(look(street, ours))
                held[street] = theirs
        for street in ("Betting#1", "Betting#2", "Betting#3"):
            place = knowledge.place_shown(int(masks(theirs)), SimpleNamespace(street=street))
            assert place == pytest.approx(float(V.tables.place(held[street][None], DONE[street])[0]))


# --- passing ------------------------------------------------------------------------------------------------

def test_obvious_passes():
    act = V.special_play(V).act
    given = lambda street, hand: {hand[i] for i in act(look_obs(street, hand), "pass", 0.5).value}
    # Keep four aces; keep a full house and give the two cards it doesn't need; keep the best flush.
    assert given("TriplePass", ("As", "Ah", "Ad", "Ac", "2s", "7h", "9d")) == {"2s", "7h", "9d"}
    assert given("DoublePass", ("Ks", "Kh", "Kd", "4c", "4s", "7h", "9d")) == {"7h", "9d"}
    assert given("SinglePass", ("2s", "5s", "9s", "Js", "Ks", "Qs", "3d")) <= {"3d", "2s"}
    assert given("SinglePass", ("Ks", "Kh", "Kd", "4c", "4s", "7h", "9d")) <= {"7h", "9d"}


def look_obs(street, hand):
    return SimpleNamespace(street=street, hand=hand)


def test_looking_ahead_sees_what_a_gift_does():
    """We hold two pair, queens and nines. They certainly hold three fives and nothing else useful, so
    our lone five would give them four of a kind."""
    ours = ("Qs", "Qh", "9d", "9c", "5h", "Ks", "2d")
    theirs = np.array([to_mask(["5s", "5d", "5c", "Jd", "8c", "3h", "4h"])], dtype=np.int64)
    choice = V.special_play(V).act(look_obs("SinglePass", ours), "pass", 0.5, Range(theirs, np.ones(1), complete=False))
    assert ours[choice.value[0]] != "5h"


def test_every_bot_plays_by_the_rules(game):
    """Thousands of random situations of the real engine: passes are always valid, and in the extra
    turn after a limp and a check we never raise."""
    random.seed(8)
    rng, special, extra, passes = random.Random(9), V.special_play(V), 0, 0
    for _ in range(400):
        e = game.engine
        deck = e.eval7.Deck()
        deck.shuffle()
        s = e.GameState(0, 0, [None, None], [10, 20], [4990, 4980], [deck.deal(7), deck.deal(7)], None)
        while type(s).__name__ == "GameState":
            obs = V.observe(game.info(), anaconda_view(game, s))
            if "pass" in obs.kinds:
                action = V.fix_special(obs, special.act(obs, "pass", 0.5))
                assert len(set(action.value)) == GIVE[obs.street]
                passes += 1
                s = s.apply_action(e.ActionPass(list(action.value)))
                continue
            if obs.street == "Betting#1" and not obs.is_bb and obs.to_call == 0:
                extra += 1
                assert obs.kinds == {"check"}
            kind = rng.choice(sorted(obs.kinds - ({"fold"} if rng.random() < 0.7 else set())))
            s = s.apply_action({"fold": e.ActionFold, "call": e.ActionCall, "check": e.ActionCheck}[kind]() if kind != "raise"
                               else e.ActionRaise(rng.choice((obs.raise_min, obs.raise_max, (obs.raise_min + obs.raise_max) // 2))))
    assert extra > 20 and passes > 1200


def anaconda_view(game, s):
    """The organisers' PokerState for the player to act."""
    active = s.dealer % 2
    hands = [[], []]
    hands[active] = [str(c) for c in s.hands[active]]
    return game.states.PokerState(game.states.GameState(s.dealer, s.street, s.wagers, s.chips, hands, None), active)


@pytest.mark.parametrize("bad", [None, 3, (0, 1), (0, 1, 1), (0, 1, 7), (-1, 0, 1), ("a", 0, 1), (0, 1, 2, 3)])
def test_nonsense_passes_are_refused(bad):
    assert V.fix_special(look_obs("TriplePass", ()), Action("pass", bad)) is None
    assert V.fix_special(look_obs("TriplePass", ()), Action("pass", (4, 0, 6))).value == (4, 0, 6)


def test_given_and_kept_are_all_seven_cards():
    assert card_indices(("2c", "As")).tolist() == [0, 51]
    for give, positions in GIVEN.items():
        assert positions.shape == (comb(7, give), give)
