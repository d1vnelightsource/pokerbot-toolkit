"""The evaluator, judged by known counts, eval7 and brute force."""
import itertools

import eval7
import numpy as np
import pytest

from toolkit.cards import CARD_BIT, FULL_DECK, all_subsets, card_bits, to_cards, to_mask
from toolkit.evaluator import Showdown, evaluate, evaluate_all

NAMES = list(CARD_BIT)
SEVEN = {name: eval7.Card(name) for name in NAMES}


def deal(rng, n, size):
    """n random sets, as (index array, masks)."""
    index = rng.random((n, 52)).argsort(axis=1)[:, :size]
    return index, (1 << index.astype(np.int64)).sum(axis=1)


def judge(index):
    return np.array([eval7.evaluate([SEVEN[NAMES[i]] for i in row]) for row in index])


def test_every_five_card_hand():
    """All 2,598,960 hands: the category counts are known exactly."""
    hands = all_subsets(FULL_DECK, 5)
    assert len(hands) == 2598960
    counts = np.bincount(evaluate(hands) >> 26, minlength=9)
    assert counts.tolist() == [1302540, 1098240, 123552, 54912, 10200, 5108, 3744, 624, 40]


@pytest.mark.parametrize("size", [5, 6, 7])
def test_same_order_as_eval7(size):
    """Not only the same winner in some pairs: the full orderings must match one to one."""
    rng = np.random.default_rng(size)
    index, hands = deal(rng, 60000, size)
    ours, theirs = evaluate(hands), judge(index)
    order = np.lexsort((theirs, ours))
    a, b = ours[order], theirs[order]
    assert (np.diff(b) >= 0).all()
    assert ((np.diff(a) == 0) == (np.diff(b) == 0)).all()


@pytest.mark.parametrize("size", [8, 9, 11])
def test_more_than_seven_cards(size):
    """eval7 stops at seven cards, so take the best over every five-card subset."""
    rng = np.random.default_rng(size)
    index, hands = deal(rng, 300, size)
    choose = np.array(list(itertools.combinations(range(size), 5)))
    subsets = (1 << index.astype(np.int64))[:, choose].sum(axis=2)
    assert (evaluate(hands) == evaluate(subsets).max(axis=1)).all()


@pytest.mark.parametrize("cards, category", [
    ("As 2s 3s 4s 5s Kd Kh", 8), ("Ah 2s 3s 4s 5s Kd Qh", 4), ("Kh Kd Ks Kc 2s 2d 2h", 7),
    ("Kh Kd Ks 3c 3s 3d 2h", 6), ("Kh Kd 3s 3c 2s 2d 9h", 2), ("Qs Ks As 2s 3s 4d 5d", 5),
    ("Js Qs Ks As 2s 3d 4d", 5), ("2c 2d 2h 5s 5d 5h 2s 5c", 7)])
def test_tricky_hands(cards, category):
    assert evaluate(np.array([to_mask(cards.split())]))[0] >> 26 == category


@pytest.mark.parametrize("hole", [1, 2, 3, 4, 7])
@pytest.mark.parametrize("boards", [1, 5, 40])
def test_whole_tables_equal_single_evaluations(hole, boards):
    """evaluate_all scores hands by their ranks and adds flushes later. It must give exactly what
    evaluate gives for every pair of a hand and a board that share no card."""
    rng = np.random.default_rng(hole * 100 + boards)
    _, hands = deal(rng, 1500 if hole > 1 else 40, hole)
    # Half the boards from only two suits, so that flushes and straight flushes are common.
    _, any_board = deal(rng, boards, 5)
    two_suits = np.array([sum(1 << int(c) for c in rng.permutation(26)[:5]) for _ in range(boards)], dtype=np.int64)
    for some in (any_board, two_suits):
        table, apart = evaluate_all(np.unique(hands), some), (np.unique(hands)[None, :] & some[:, None]) == 0
        single = evaluate(np.unique(hands)[None, :] | some[:, None])
        assert table.shape == single.shape and (table[apart] == single[apart]).all() and apart.sum() > boards
    if boards == 40:                    # the case with flushes was really tested
        assert (single[apart] >> 26 == 5).mean() > 0.05


def test_must_use_two_hole_cards():
    """Omaha rule against eval7: exactly two of four hole cards, three of five board cards."""
    rng = np.random.default_rng(4)
    index, _ = deal(rng, 400, 9)
    bits = 1 << index.astype(np.int64)
    sd = Showdown(use_hole=2)
    ours = sd.score(sd.hole_parts(bits[:, :4].sum(axis=1)), sd.board_parts(bits[:, 4:].sum(axis=1)))
    theirs = np.array([max(judge([list(h) + list(b)])[0]
                           for h in itertools.combinations(row[:4], 2)
                           for b in itertools.combinations(row[4:], 3)) for row in index[:400]])
    order = np.lexsort((theirs, ours))
    assert (np.diff(theirs[order]) >= 0).all()
    assert ((np.diff(ours[order]) == 0) == (np.diff(theirs[order]) == 0)).all()


def test_card_sets():
    assert to_cards(to_mask(["As", "2c", "Td"])) == ["2c", "Td", "As"]
    assert len(card_bits(FULL_DECK)) == 52
    with pytest.raises(ValueError):
        to_mask(["As", "As"])
    with pytest.raises(KeyError):
        to_mask(["1s"])
    assert len(all_subsets(0b1111, 2)) == 6 and len(all_subsets(0b1, 2)) == 0
