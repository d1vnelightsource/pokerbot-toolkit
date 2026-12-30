"""Toss: which card we throw onto the board, and what their throw tells us."""
import itertools
import random
from types import SimpleNamespace

import eval7
import numpy as np
import pytest

from arena import fast
from arena.roster import file_for
from toolkit.cards import CARD_BIT, FULL_DECK, to_mask
from toolkit.config import FULL_EFFORT, LIMITS, MINIMAL_EFFORT
from toolkit.knowledge import knowledge_for
from toolkit.odds import odds_for
from toolkit.ranges import Range
from variants.toss import Toss, card_numbers, helps, thrown_by

V = Toss(LIMITS)
DECK = list(CARD_BIT)
E = {name: eval7.Card(name) for name in DECK}


def score(cards):
    return eval7.evaluate([E[c] for c in cards])


def spot(hand, board, big_blind, street="toss", hand_num=1, terminal=False, shown=()):
    return SimpleNamespace(street=street, hand=tuple(hand), board=tuple(board), opp_cards=tuple(shown), is_bb=big_blind,
                           hand_num=hand_num, terminal=terminal)


# --- which card to throw -------------------------------------------------------------------------------

@pytest.mark.parametrize("flop, hand, worst_gift, best_gift", [
    (["As", "9h"], ["2c", "Ad", "Kd"], "Ad", "2c"),         # an ace gives every ace two pairs or trips
    (["7h", "6h"], ["2c", "8h", "Kd"], "8h", "2c"),         # helps straights and flushes at once
    (["Jc", "Jd"], ["Js", "3h", "9s"], "Js", "3h"),         # three jacks on the board for everyone
    (["5s", "4s"], ["Ks", "2d", "9s"], None, "2d"),         # never the third spade
])
def test_obvious_throws(flop, hand, worst_gift, best_gift):
    """By the table, and by looking ahead against any hand they may hold, from both seats, and whatever
    the order of our cards."""
    rng = np.random.default_rng(1)
    for order in itertools.permutations(hand):
        value = dict(zip(order, helps(card_numbers(flop), card_numbers(order))))
        assert min(value, key=value.get) == best_gift and worst_gift in (None, max(value, key=value.get))
        special = V.special_play(V)
        assert order[special.act(spot(order, flop, True), "toss", 0.5).value] == best_gift
        for big_blind, board in ((True, flop), (False, [*flop, "Td"])):
            seen = to_mask(order) | to_mask(board)
            theirs = Range.sampled(3 if big_blind else 2, FULL_DECK & ~seen, rng=rng, sample=600)
            assert order[special.act(spot(order, board, big_blind), "toss", 0.5, theirs).value] == best_gift


@pytest.mark.parametrize("big_blind", [False, True])
def test_chances_after_each_throw_are_right(big_blind):
    """Against exact enumeration of turn and river by the organisers' evaluator. If we throw first, they
    throw afterwards, by the table, and their card counts for us, too."""
    rng, special = random.Random(4), V.special_play(V)
    special.RUNOUTS = 1500
    size = 3 if big_blind else 2
    for _ in range(4):
        cards = rng.sample(DECK, 6 + 8 * size)
        hand, board, rest = cards[:3], cards[3:5] if big_blind else cards[3:6], cards[6:]
        order = sorted((rest[i:i + size] for i in range(0, 8 * size, size)), key=to_mask)
        weights = np.array([rng.random() for _ in order])
        theirs = Range(np.array([to_mask(h) for h in order]), weights / weights.sum())
        gifts = [[h[helps(card_numbers(board[:2]), card_numbers(h)).argmin()]] if big_blind else [] for h in order]
        unseen = [c for c in DECK if c not in hand + board]
        found = special.chances(spot(hand, board, big_blind), card_numbers(hand), card_numbers(board[:2]), theirs)
        for i, ours in enumerate(hand):
            won = total = 0.0
            for later in itertools.combinations(unseen, 2):
                for held, gift, w in zip(order, gifts, theirs.weights):
                    if not set(later) & set(held):
                        mine, other = score([*hand, *board, *gift, *later]), score([*held, *board, ours, *later])
                        won, total = won + w * (0.5 if mine == other else mine > other), total + w
            assert found[i] == pytest.approx(won / total, abs=0.03)


def test_simple_bots_throw_in_different_ways():
    """Our pool should not consist of people who all think like us."""
    special = V.special_play(V)
    obs = spot(["8h", "Kd", "9c"], ["7h", "6h"], True)      # the lowest card gives them the straight flush draw
    assert obs.hand[special.act(obs, "toss", 0.5).value] == "Kd"
    special.sloppy = 0.1
    assert obs.hand[special.act(obs, "toss", 0.5).value] == "8h"
    special.sloppy = 0.05
    assert len({special.act(obs, "toss", 0.5).value for _ in range(60)}) >= 2


# --- what we know about their hand -----------------------------------------------------------------------

def test_who_threw_which_card():
    board = ["As", "9h", "2c", "7d", "Kd", "3s"]
    assert (thrown_by(board, True), thrown_by(board, False)) == ("2c", "7d")
    assert thrown_by(board[:3], True) == "2c" and thrown_by(board[:3], False) is None and thrown_by(board[:2], True) is None


@pytest.mark.parametrize("big_blind", [True, False])
def test_what_we_claim_to_know_is_always_true(big_blind):
    """Their real cards must always be on our list, however oddly they throw. The list has two-card hands
    after their throw, and never a card that we can see elsewhere."""
    rng, knowledge = random.Random(3), knowledge_for(V, odds_for(V, seed=1))
    for _ in range(100):
        cards = rng.sample(DECK, 10)
        ours, theirs, flop, later = cards[:3], cards[3:6], cards[6:8], cards[8:]
        start = spot(ours, [], big_blind, "pre-flop")
        assert all(int(h).bit_count() == 3 for h in knowledge.start(start).hands[:50])
        assert knowledge.dealt_again(start) is None and knowledge.their_cards(start) == 3
        our_card, their_card = rng.choice(ours), rng.choice(theirs)
        if big_blind:           # we throw first and know nothing yet
            assert knowledge.dealt_again(spot(ours, flop, True)) is None
            board = [*flop, our_card, their_card]
            obs = spot([c for c in ours if c != our_card], board, True, "flop")
        else:                   # their card is on the board when we choose ours
            board = [*flop, their_card]
            obs = spot(ours, board, False)
        fresh, then = knowledge.dealt_again(obs)
        assert knowledge.dealt_again(obs) is None and knowledge.their_cards(obs) == 2
        kept = to_mask([c for c in theirs if c != their_card])
        assert fresh.weights[fresh.hands == kept].sum() > 0 and fresh.weights.sum() == pytest.approx(1.0)
        assert not (fresh.hands & (to_mask(obs.hand) | to_mask(board))).any()
        places = then(SimpleNamespace(street="pre-flop"))
        assert len(places) == len(fresh.hands) and 0 <= places.min() < places.max() <= 1
        if not big_blind:
            board = [*board, our_card]
            obs = spot([c for c in ours if c != our_card], board, False, "flop")
        for cards_out in (board, board + later[:1], board + later):
            now = spot(obs.hand, cards_out, big_blind, "river")
            left = knowledge.narrow([fresh], now)[0]
            assert (left.hands == kept).any() == (not kept & to_mask(cards_out))
            for effort in (FULL_EFFORT, MINIMAL_EFFORT):
                assert len(knowledge.wins(left, now, effort)) == len(knowledge.places_now(left.hands, now, effort)) == len(left)


def test_a_throw_tells_about_the_cards_kept():
    """Whoever throws a deuce on a flop of ace-nine probably had no worse card. Whoever throws an ace must
    have held even better gifts, or does not care."""
    knowledge = knowledge_for(V, odds_for(V, seed=1))
    chance = lambda three, card: knowledge._would_throw(card_numbers(sorted(three, key=to_mask_one))[None], card_numbers([card])[0],
                                                        card_numbers(["As", "9h"]))[0]
    to_mask_one = lambda c: to_mask([c])
    assert chance(["2c", "Ad", "Kd"], "2c") > 0.6 and chance(["2c", "Ad", "Kd"], "Ad") < 0.1
    assert sum(chance(["2c", "Ad", "Kd"], c) for c in ("2c", "Ad", "Kd")) == pytest.approx(1.0)


def test_our_chance_is_estimated_well():
    """In real matches between our bot and random rivals: what we said on the flop against what came out."""
    said, real, hands = [], fast.new_player, {}

    def spy(entry, seed):
        player = real(entry, seed)
        if "core" in str(entry).lower():
            bot, look = player.strategy, player.strategy.look

            def looking(obs, effort):
                opp, places, wins = look(obs, effort)
                if obs.street == "flop":
                    said.append((obs.hand_num, obs.hand, obs.board, float(opp.weights @ wins)))
                return opp, places, wins
            bot.look = looking
        else:
            move = player.get_move

            def moving(info, state):
                hands[info.round_num] = tuple(state.my_hand)
                return move(info, state)
            player.get_move = moving
        return player
    fast.new_player = spy
    try:
        for i in range(2):
            hands.clear()
            before = len(said)
            fast.play_match("toss", f"{file_for('toss', 'bots.core:Core')}@REDUCED", f"{file_for('toss', 'regulars')}@MINIMAL", f"calibration{i}", hands=500)
            said[before:] = [(hands.get(n), h, b, p) for n, h, b, p in said[before:]]
    finally:
        fast.new_player = real
    rng, rows = random.Random(1), []
    for theirs, ours, board, chance in said:
        if theirs is None or len(theirs) != 2:
            continue
        rest = [c for c in DECK if c not in (*ours, *board, *theirs)]
        won = []
        for _ in range(60):
            later = rng.sample(rest, 2)
            a, b = score([*ours, *board, *later]), score([*theirs, *board, *later])
            won.append(0.5 if a == b else float(a > b))
        rows.append((chance, np.mean(won)))
    rows = np.array(rows)
    assert len(rows) > 300
    assert abs(rows[:, 0].mean() - rows[:, 1].mean()) < 0.05
    ignorant = np.mean((rows[:, 1] - rows[:, 1].mean()) ** 2)
    assert np.mean((rows[:, 0] - rows[:, 1]) ** 2) < 0.8 * ignorant


# --- the rules ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("junk", [None, "x", -1, 3, 1.0e9, (0,), [1, 2], float("nan"), object(), True])
def test_nonsense_throws_are_refused(junk):
    assert V.fix_special(None, SimpleNamespace(kind="toss", value=junk)) is None


def test_every_bot_throws_a_card_it_holds():
    """All pool bots over the organisers' engine: exactly one throw each whenever a flop is dealt."""
    for name in ("random", "caller", "maniac", "adaptive", "regulars", "pot_odds"):
        us = fast.play_match("toss", f"{file_for('toss', name)}@MINIMAL", file_for("toss", "caller"), "throws", hands=60, keep_log=True)
        assert us["bots"][0]["problems"] == us["bots"][0]["errors"] == us["bots"][0]["fallback"] == 0
        throws = [line for line in us["log"] if line.startswith("BOT_A X")]
        flops = sum(line.startswith("Flop") for line in us["log"])
        assert flops and len(throws) * 3 == flops and {t[-1] for t in throws} <= {"0", "1", "2"}


# --- the chances between starting hands ------------------------------------------------------------------

def simulate(hand, deals, rng, theirs=None):
    """Our chance with these three cards if both throw the card that helps least by the table."""
    won, rest = 0.0, [c for c in DECK if c not in (*hand, *(theirs or ()))]
    for _ in range(deals):
        cards = rng.sample(rest, 7)
        other, flop, later = theirs or cards[:3], cards[3:5], cards[5:]
        ours, his = (h[int(helps(card_numbers(flop), card_numbers(h)).argmin())] for h in (hand, other))
        mine, yours = score([*hand, *flop, *later, his]), score([*other, *flop, *later, ours])
        won += 0.5 if mine == yours else mine > yours
    return won / deals


def test_stored_chances_match_real_deals():
    rng, table = random.Random(8), odds_for(V, seed=1).table
    said, seen = [], []
    for _ in range(14):
        cards = rng.sample(DECK, 6)
        ours, theirs = cards[:3], cards[3:]
        said.append(table.against_each(to_mask(ours), np.array([to_mask(theirs)]))[0])
        seen.append(simulate(ours, 1200, rng, theirs))
        assert said[-1] + table.against_each(to_mask(theirs), np.array([to_mask(ours)]))[0] == pytest.approx(1.0, abs=0.02)
    assert np.sqrt(np.mean((np.array(said) - seen) ** 2)) < 0.045 and np.corrcoef(said, seen)[0, 1] > 0.95


def test_starting_hands_are_ranked_as_they_really_do():
    """Small pairs are worth far more here than in Hold'em, because opponents throw low cards."""
    rng, places = random.Random(9), odds_for(V, seed=1).table.places
    hands = [["As", "Ah", "Ks"], ["2c", "2d", "3h"], ["8c", "Tc", "Kd"], ["5c", "Jc", "8d"], ["7c", "2d", "3h"]]
    chances = [simulate(h, 2500, rng) for h in hands]
    order = places(np.array([to_mask(h) for h in hands]))
    assert list(np.argsort(chances)) == list(np.argsort(order)) == [4, 3, 2, 1, 0]
