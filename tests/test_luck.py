"""Removing luck must never change what is being measured, only the noise around it."""
import random
import sys

import numpy as np
import pytest

from arena import fast
from arena.duels import flip, play_pair
from arena.luck import chance, luck_of_deals
from arena.roster import file_for
from toolkit.cards import card_bits, to_cards, to_mask, FULL_DECK
from toolkit.evaluator import Showdown

DECK = [r + s for r in "23456789TJQKA" for s in "cdhs"]


def deal(seed, board_cards):
    cards = random.Random(seed).sample(DECK, 4 + board_cards)
    return [to_mask(cards[:2]), to_mask(cards[2:4])], to_mask(cards[4:])


@pytest.mark.parametrize("board_cards", [4, 5])
def test_chance_agrees_with_the_organisers_evaluator(board_cards):
    import eval7
    for seed in range(12):
        hands, board = deal(seed, board_cards)
        score = lambda h, extra: eval7.evaluate([eval7.Card(c) for c in to_cards(h | board) + extra])
        rest = to_cards(FULL_DECK & ~(hands[0] | hands[1] | board))
        results = [score(hands[0], [c]) - score(hands[1], [c]) for c in rest] if board_cards == 4 else \
            [score(hands[0], []) - score(hands[1], [])]
        want = np.mean([1.0 if r > 0 else 0.5 if r == 0 else 0.0 for r in results])
        assert chance(hands, board, 5, Showdown(), np.random.default_rng(1)) == pytest.approx(want)


@pytest.mark.parametrize("board_cards", [3, 4])
def test_luck_of_the_next_card_is_exactly_zero_on_average(board_cards):
    """The property everything rests on: over all possible next cards, luck cancels."""
    for seed in range(4):
        hands, board = deal(seed, board_cards)
        rest = card_bits(FULL_DECK & ~(hands[0] | hands[1] | board))
        luck = [luck_of_deals(hands, [(board, board | int(card), 1000)], 5, np.random.default_rng(1)) for card in rest]
        assert np.mean(luck) == pytest.approx(0.0, abs=1e-7) and np.std(luck) > 10


def test_luck_of_the_flop_is_zero_on_average():
    """There are too many flops to try them all, so the chance before the flop is an estimate."""
    hands, _ = deal(3, 0)
    rng, live = np.random.default_rng(2), card_bits(FULL_DECK & ~(hands[0] | hands[1]))
    luck = [luck_of_deals(hands, [(0, int(rng.choice(live, 3, replace=False).sum()), 100)], 5, rng) for _ in range(1500)]
    assert abs(np.mean(luck)) < 3.5 * np.std(luck) / len(luck) ** 0.5 < 3.5


@pytest.fixture(scope="module")
def match():
    return fast.play_match("prelims", file_for("prelims", "pot_odds"), file_for("prelims", "random"), "luck", hands=600)


def test_luck_is_reported_for_every_hand_and_can_be_repeated(match):
    again = fast.play_match("prelims", file_for("prelims", "pot_odds"), file_for("prelims", "random"), "luck", hands=600)
    assert len(match["luck"]) == 600 and match["luck"] == again["luck"] and match["payoffs"] == again["payoffs"]
    assert sum(x == 0 for x in match["luck"]) < 600         # some hands saw a flop


def test_removing_luck_removes_noise_but_not_the_result(match):
    luck, payoffs = np.array(match["luck"]), np.array(match["payoffs"], float)
    assert np.var(payoffs - luck) < 0.85 * np.var(payoffs)
    assert abs(luck.mean()) < 3.5 * luck.std() / len(luck) ** 0.5


def test_both_seats_see_opposite_luck():
    a, b = file_for("prelims", "pot_odds"), file_for("prelims", "maniac")
    pair = play_pair("prelims", a, b, "sides", 80)
    assert flip(pair)["fair_per_hand"] == -pair["fair_per_hand"] != 0
    assert play_pair("prelims", a, a, "sides", 80)["fair_per_hand"] == 0


def test_an_all_in_counts_for_the_equity_it_had():
    """Once all the money is in, nothing but luck is left: the fair result is pot times chance."""
    stack = 5000
    for seed in range(8):
        hands, _ = deal(seed, 0)
        cards = [to_mask([c]) for c in random.Random(seed).sample(to_cards(FULL_DECK & ~(hands[0] | hands[1])), 5)]
        flop, turn, river = sum(cards[:3]), sum(cards[:4]), sum(cards)
        won = chance(hands, river, 5, Showdown(), None) * 2 * stack - stack
        luck = luck_of_deals(hands, [(0, flop, 2 * stack), (flop, turn, 2 * stack), (turn, river, 2 * stack)], 5,
                             np.random.default_rng(seed))
        before = np.mean([chance(hands, 0, 5, Showdown(), np.random.default_rng(i)) for i in range(40)])
        assert won - luck == pytest.approx(before * 2 * stack - stack, abs=2 * stack * 0.08)
