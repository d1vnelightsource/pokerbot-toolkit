"""Every method against independent brute force written with eval7."""
import bisect
import itertools
import random
import time

import eval7
import numpy as np
import pytest

from toolkit.cards import CARD_BIT, FULL_DECK, to_cards, to_mask
from toolkit.clock import Budget, Level
from toolkit.evaluator import Showdown
from toolkit.odds import OddsEngine
from toolkit.ranges import Range
from toolkit.start_data import START_DATA
from toolkit.start_table import KINDS, StartTable, hand_kind

NAMES = list(CARD_BIT)
SEVEN = {name: eval7.Card(name) for name in NAMES}
TABLE = StartTable.unpack(START_DATA)
AMPLE = 60.0


def brute_force(mine, board, hands, weights, board_size, dead=(), best=None):
    """Plain Python, card by card, sharing nothing with the engine."""
    best = best or (lambda hole, b: eval7.evaluate([SEVEN[c] for c in (*hole, *b)]))
    seen = {*mine, *board, *dead}
    won = total = 0.0
    for hand, weight in zip(hands, weights):
        if weight == 0 or seen & set(hand):
            continue
        rest = [c for c in NAMES if c not in seen and c not in hand]
        for extra in itertools.combinations(rest, board_size - len(board)):
            full = (*board, *extra)
            a, b = best(mine, full), best(hand, full)
            won += weight * (1.0 if a > b else 0.5 if a == b else 0.0)
            total += weight
    return won / total


def random_spot(rng, hole, board, count, dead=0):
    """My cards, a board, dead cards, and `count` weighted opponent hands (some impossible)."""
    cards = rng.sample(NAMES, hole + board + dead)
    hands = {frozenset(rng.sample(NAMES, hole)) for _ in range(count)}
    hands = [tuple(sorted(h)) for h in sorted(hands, key=sorted)]
    weights = [rng.choice([0.0, 0.2, 1.0, rng.random()]) for _ in hands]
    return cards[:hole], cards[hole:hole + board], cards[hole + board:], hands, weights


def as_range(hands, weights):
    w = np.array(weights, dtype=float)
    return Range(np.array([to_mask(h) for h in hands], dtype=np.int64), w / w.sum())


@pytest.mark.parametrize("hole, board, final, count", [
    (2, 5, 5, 60), (2, 4, 5, 25), (2, 3, 5, 3),         # Hold'em river, turn, flop
    (1, 3, 4, 20), (1, 5, 6, 20),                       # one hole card
    (3, 3, 4, 20), (3, 4, 4, 40),                       # three hole cards, short board
    (5, 0, 0, 60), (7, 0, 0, 60),                       # no board at all, as in Anaconda
])
def test_exact_matches_brute_force(hole, board, final, count):
    rng = random.Random(hole * 100 + board * 10 + final)
    odds = OddsEngine(seed=1)
    for _ in range(4):
        mine, shown, dead, hands, weights = random_spot(rng, hole, board, count, dead=2)
        got = odds.equity(to_mask(mine), to_mask(shown), as_range(hands, weights), final,
                          dead=to_mask(dead), max_s=AMPLE)
        assert got.method == "exact" and got.error == 0
        assert got.value == pytest.approx(brute_force(mine, shown, hands, weights, final, dead), abs=1e-9)


def test_exact_omaha_matches_brute_force():
    def best(hole, board):
        return max(eval7.evaluate([SEVEN[c] for c in (*h, *b)])
                   for h in itertools.combinations(hole, 2) for b in itertools.combinations(board, 3))

    rng, odds = random.Random(8), OddsEngine(Showdown(use_hole=2), seed=1)
    for board, count in ((5, 20), (4, 3)):
        mine, shown, _, hands, weights = random_spot(rng, 4, board, count)
        got = odds.equity(to_mask(mine), to_mask(shown), as_range(hands, weights), 5, max_s=AMPLE)
        assert got.method == "exact"
        assert got.value == pytest.approx(brute_force(mine, shown, hands, weights, 5, best=best), abs=1e-9)


def test_exact_matches_eval7_ranges():
    """eval7 has its own range calculators (equal weights only).

    Its "exact" one is right only on a full board: on the flop and turn it disagrees with
    brute force and with eval7's own Monte Carlo, so there we compare with the latter.
    """
    text = "77+,A9s+,KTs+,QJs,AJo+,KQo,54s"
    hands = [h for h, _ in eval7.HandRange(text).hands]
    masks = np.array([to_mask([str(c) for c in h]) for h in hands], dtype=np.int64)
    opp = Range(masks, np.full(len(masks), 1 / len(masks)))
    rng, odds = random.Random(3), OddsEngine(seed=1)
    for board in (3, 4, 5):
        for _ in range(5):
            cards = rng.sample(NAMES, 2 + board)
            spot = ([SEVEN[c] for c in cards[:2]], eval7.HandRange(text), [SEVEN[c] for c in cards[2:]])
            got = odds.equity(to_mask(cards[:2]), to_mask(cards[2:]), opp, 5, max_s=AMPLE)
            assert got.method == "exact"
            if board == 5:
                assert got.value == pytest.approx(eval7.py_hand_vs_range_exact(*spot), abs=1e-6)
            else:
                assert got.value == pytest.approx(eval7.py_hand_vs_range_monte_carlo(*spot, 1000000), abs=0.0025)


@pytest.mark.parametrize("hole, board, final, use_hole", [
    (2, 3, 5, None), (2, 4, 5, None), (2, 5, 5, None), (7, 0, 0, None), (3, 3, 5, None), (4, 4, 5, 2)])
def test_stated_error_is_honest(hole, board, final, use_hole):
    """The true value must fall inside the 95% interval about 95% of the time."""
    rng = random.Random(hole * 31 + board)
    odds = OddsEngine(Showdown(use_hole), seed=5)
    inside = runs = 0
    for _ in range(10):
        mine, shown, _, hands, weights = random_spot(rng, hole, board, 40)
        opp = as_range(hands, weights)
        known = to_mask(mine) | to_mask(shown)
        truth = odds.equity(to_mask(mine), to_mask(shown), opp, final, max_s=AMPLE).value
        for _ in range(40):
            got = odds._sampled(to_mask(mine), to_mask(shown), opp.without(known), final - board, 0,
                                FULL_DECK & ~known, 1e-9, 0.0)
            assert got.method == "sampled" and got.trials > 0
            inside += abs(got.value - truth) <= got.error
            runs += 1
    assert inside / runs > 0.93


def test_cards_still_to_come_to_me():
    """I hold two of my final three cards: compare with averaging over the third."""
    rng, odds = random.Random(12), OddsEngine(seed=2)
    mine, shown, _, hands, weights = random_spot(rng, 2, 4, 15)
    hands = [tuple(sorted(set(h) | {c})) for h, c in zip(hands, rng.sample(NAMES, len(hands)))
             if c not in h]
    weights = weights[:len(hands)]
    won = total = 0.0
    for hand, w in zip(hands, weights):
        if set(hand) & {*mine, *shown}:
            continue
        for c in NAMES:
            if c in hand or c in mine or c in shown:
                continue
            won += w * brute_force([*mine, c], shown, [hand], [1.0], 4)
            total += w
    got = odds.equity(to_mask(mine), to_mask(shown), as_range(hands, weights), 4, my_total=3,
                      max_s=0.2, target=0.002)
    assert got.method == "sampled" and abs(got.value - won / total) <= 2 * got.error


def test_cut_short_exact_run_is_a_fair_sample():
    """If exact turns out slower than expected it stops early and says so."""
    odds = OddsEngine(seed=3)
    mine, board = to_mask(["As", "Kd"]), to_mask(["2c", "7h", "9d"])
    opp = Range.start(2, FULL_DECK & ~(mine | board))
    truth = odds.equity(mine, board, opp, 5, max_s=AMPLE).value
    live = FULL_DECK & ~(mine | board)
    got = [odds._exact(mine, board, opp.hands, opp.weights, 2, live, 0.002) for _ in range(60)]
    assert all(g.method == "sampled" and g.error > 0 for g in got)
    assert np.mean([abs(g.value - truth) <= g.error for g in got]) > 0.85


def test_table_matches_exact_enumeration():
    """Random starting matchups, enumerated over all 1,712,304 boards."""
    rng, odds = random.Random(21), OddsEngine(seed=1)
    worst = 0.0
    for _ in range(6):
        cards = rng.sample(NAMES, 4)
        mine = to_mask(cards[:2])
        kind = int(hand_kind(np.array([to_mask(cards[2:])]))[0])
        every = Range.start(2, FULL_DECK & ~mine)
        same = every._keep(hand_kind(every.hands) == kind)
        exact = odds.equity(mine, 0, same, 5, max_s=1e9)
        assert exact.method == "exact"
        worst = max(worst, abs(exact.value - TABLE.lookup(mine, same)))
    assert worst < TABLE.ERROR


def test_table_known_values():
    kind = lambda text: int(hand_kind(np.array([to_mask(text.split())]))[0])
    e = TABLE.equity
    assert np.allclose(e + e.T, 1.0, atol=1e-4)
    assert e[kind("As Ah"), kind("Ks Kh")] == pytest.approx(0.8195, abs=0.002)
    assert TABLE.place[kind("As Ah")] > 0.99 and TABLE.place[kind("7s 2h")] < 0.1
    assert len(set(hand_kind(Range.start(2, FULL_DECK).hands).tolist())) == KINDS


def test_picks_the_right_method():
    odds = OddsEngine(table=TABLE, seed=1)
    mine = to_mask(["As", "Kd"])
    opp = Range.start(2, FULL_DECK & ~mine)
    assert odds.equity(mine, 0, opp, 5).method == "table"
    assert odds.equity(mine, to_mask(["2c", "7h", "9d"]), opp, 5).method == "sampled"
    assert odds.equity(mine, to_mask(["2c", "7h", "9d", "Th", "Jc"]), opp, 5).method == "exact"
    # A dead card or a different game makes the table wrong, so it must not be used.
    assert odds.equity(mine, 0, opp, 5, dead=to_mask(["Ah"])).method == "sampled"
    assert odds.equity(mine, 0, opp, 4).method == "sampled"
    assert odds.equity(mine, 0, opp.holding(to_mask(["Ah"])), 5).method == "sampled"
    assert odds.equity(mine, 0, opp._keep(np.zeros(len(opp), bool)), 5).method == "none"


@pytest.mark.parametrize("hole, board, use_hole", [(2, 3, None), (2, 4, None), (4, 3, 2), (7, 0, None)])
def test_stays_inside_its_time(hole, board, use_hole):
    odds, rng = OddsEngine(Showdown(use_hole), seed=1), random.Random(2)
    cards = rng.sample(NAMES, hole + board)
    mine, shown = to_mask(cards[:hole]), to_mask(cards[hole:])
    opp = Range.start(hole, FULL_DECK & ~(mine | shown), rng=odds.rng)
    final = 5 if board else 0
    late = []
    for allowed in (0.001, 0.003, 0.010):
        for _ in range(15):
            started = time.perf_counter()
            odds.equity(mine, shown, opp, final, max_s=allowed, target=0.0)
            late.append(time.perf_counter() - started - allowed)
    assert np.median(late) < 0.001 and np.quantile(late, 0.9) < 0.003


def test_respects_the_decision_budget():
    """With hardly any time left the answer comes at once, and admits it is rough."""
    odds = OddsEngine(seed=1)
    mine, shown = to_mask(["As", "Kd"]), to_mask(["2c", "7h", "9d"])
    opp = Range.start(2, FULL_DECK & ~(mine | shown))
    budget = Budget(Level.FULL, 0.0001, 0.01, time.perf_counter)
    got = odds.equity(mine, shown, opp, 5, budget=budget)
    assert budget.left() > -0.002
    assert got.error > budget.effort.target


@pytest.mark.parametrize("board", [3, 4])
def test_lower_levels_are_really_cheaper(board):
    """Each level must meet its own error target, in clearly less processor time than the one above.
    Measured three times each, taking the least disturbed: a shared machine has hiccups."""
    odds, rng = OddsEngine(seed=1), random.Random(4)
    spent = {}
    for level in (Level.FULL, Level.REDUCED, Level.MINIMAL) * 3:
        started = time.process_time()
        for _ in range(60):
            cards = rng.sample(NAMES, 2 + board)
            mine, shown = to_mask(cards[:2]), to_mask(cards[2:])
            opp = Range.start(2, FULL_DECK & ~(mine | shown))
            budget = Budget(level, 1.0, 1.0, time.perf_counter)
            odds.strengths(opp.hands, shown, 5, known=mine, runouts=budget.effort.runouts)
            assert odds.equity(mine, shown, opp, 5, budget=budget).error <= 1.5 * budget.effort.target
        spent[level] = min(spent.get(level, 1e9), time.process_time() - started)
    assert spent[Level.REDUCED] < 0.5 * spent[Level.FULL]
    assert spent[Level.MINIMAL] < 0.36 * spent[Level.FULL]
    assert spent[Level.MINIMAL] < spent[Level.REDUCED]


def test_quick_strengths_are_still_useful():
    """Comparing hands as they stand ignores draws, but must stay close to the truth."""
    odds, rng = OddsEngine(seed=1), random.Random(9)
    gaps = []
    for _ in range(10):
        shown = to_mask(rng.sample(NAMES, 3))
        hands = Range.start(2, FULL_DECK & ~shown).hands
        fine = odds.strengths(hands, shown, 5, runouts=1000, max_s=AMPLE)
        gaps.append(np.abs(odds.strengths(hands, shown, 5, runouts=0) - fine).mean())
    assert np.mean(gaps) < 0.15


def places_by_hand(hands, board, best):
    """Plain Python: share of hands beaten, counting ties (and itself) as half."""
    scores = [best(to_cards(h), board) for h in hands]
    ordered = sorted(scores)
    return [(bisect.bisect_left(ordered, x) + bisect.bisect_right(ordered, x)) / (2 * len(ordered)) for x in scores]


@pytest.mark.parametrize("seed", range(4))
def test_strengths_are_exact_on_the_river(seed):
    odds, rng = OddsEngine(seed=1), random.Random(seed)
    board = rng.sample(NAMES, 5)
    opp = Range.start(2, FULL_DECK & ~to_mask(board))
    want = places_by_hand(opp.hands, board, lambda h, b: eval7.evaluate([SEVEN[c] for c in (*h, *b)]))
    assert odds.strengths(opp.hands, to_mask(board), 5) == pytest.approx(want, abs=1e-12)


@pytest.mark.parametrize("hole, board, final, use_hole", [
    (2, 0, 5, None), (2, 3, 5, None), (2, 4, 5, None), (3, 3, 5, None), (4, 4, 5, 2)])
def test_strengths_are_places(hole, board, final, use_hole):
    """With cards to come: spread evenly from 0 to 1, and in the order of true equity."""
    odds, rng = OddsEngine(Showdown(use_hole), seed=1), random.Random(6)
    shown = to_mask(rng.sample(NAMES, board))
    opp = Range.start(hole, FULL_DECK & ~shown, rng=odds.rng)
    s = odds.strengths(opp.hands, shown, final, runouts=400, max_s=AMPLE)
    even = (np.arange(len(s)) + 0.5) / len(s)
    assert np.abs(np.sort(s) - even).mean() < 0.01

    pick = [rng.randrange(len(opp)) for _ in range(40)]
    true = []
    for i in pick:
        rest = Range.start(hole, FULL_DECK & ~(shown | int(opp.hands[i])), rng=odds.rng)
        true.append(odds.equity(opp.hands[i], shown, rest, final, max_s=0.05, target=0.004).value)
    ranks = lambda x: np.argsort(np.argsort(x))
    assert np.corrcoef(ranks(np.array(true)), ranks(s[pick]))[0, 1] > 0.97


def test_few_runouts_are_enough_for_strengths():
    """The 16 runouts used in play must give nearly the places that 1,000 give."""
    odds, rng = OddsEngine(seed=1), random.Random(9)
    gaps = []
    for _ in range(10):
        shown = to_mask(rng.sample(NAMES, 3))
        hands = Range.start(2, FULL_DECK & ~shown).hands
        fine = odds.strengths(hands, shown, 5, runouts=1000, max_s=AMPLE)
        gaps.append(np.abs(odds.strengths(hands, shown, 5, max_s=AMPLE) - fine).mean())
    assert np.mean(gaps) < 0.05


@pytest.mark.parametrize("board", [0, 3, 5])
def test_a_shown_card_does_not_change_how_good_a_hand_is(board):
    """They show the ace of spades. Aces must still rank near the top, not in the middle."""
    odds, rng = OddsEngine(seed=1), random.Random(3)
    shown = to_mask(rng.sample([c for c in NAMES if c[0] != "A"], board))
    everyone = Range.start(2, FULL_DECK & ~shown)
    some = everyone.holding(to_mask(["As"]))
    options = dict(runouts=1000, max_s=AMPLE)
    all_places = odds.strengths(everyone.hands, shown, 5, **options)
    got = odds.strengths(some.hands, shown, 5, among=everyone.hands, **options)
    holds = (everyone.hands & to_mask(["As"])) != 0
    assert np.abs(got - all_places[holds]).mean() < 0.02
    if board == 0:
        aces = some.hands == to_mask(["As", "Ah"])
        assert got[aces][0] > 0.98
        assert odds.strengths(some.hands, shown, 5, **options)[some.hands == to_mask(["As", "2h"])][0] < 0.2


def test_starting_hands_are_learned_while_loading():
    """Without a table, prepare_start must come close to the table's places."""
    learned = OddsEngine(seed=1)
    started = time.perf_counter()
    learned.prepare_start(2, 5)
    assert time.perf_counter() - started < 1.5
    opp = Range.start(2, FULL_DECK & ~to_mask(["As", "Kd"]))
    got = learned.strengths(opp.hands, 0, 5)
    assert np.abs(got - TABLE.places(opp.hands)).mean() < 0.02
    started = time.perf_counter()
    learned.prepare_start(3, 5)                     # three hole cards: 22,100 hands
    assert time.perf_counter() - started < 2.0
    three = Range.start(3, FULL_DECK & ~to_mask(["As", "Kd", "2c"]))
    s = learned.strengths(three.hands, 0, 5)
    assert s[three.hands == to_mask(["Ah", "Ad", "Ac"])][0] > 0.8 > 0.2 > s[three.hands == to_mask(["2h", "3d", "7c"])][0]
    learned.prepare_start(7, 0)                     # nothing to learn, and must not try
    assert set(learned._start) == {(2, 5), (3, 5)}


# --- the quick estimate for very slow machines ------------------------------------------------------

def test_rough_estimate_is_right_on_the_river_and_close_before():
    """On the river the share of hands we beat now IS our chance against any hand, but for the sample
    of 400 hands. Earlier it ignores draws, so it is only close on average."""
    rng, odds = random.Random(3), OddsEngine(table=StartTable.unpack(START_DATA), seed=3)
    deck = [r + s for r in "23456789TJQKA" for s in "cdhs"]
    for cards, close in ((5, 0.03), (4, 0.10), (3, 0.15)):
        errors = []
        for _ in range(40):
            dealt = rng.sample(deck, 2 + cards)
            mine, board = to_mask(dealt[:2]), to_mask(dealt[2:])
            true = odds.equity(mine, board, Range.start(2, FULL_DECK & ~(mine | board)), 5, max_s=0.05, target=0.005).value
            errors.append(abs(odds.rough(mine, board, 0, 2, 5) - true))
        assert np.mean(errors) < close
    assert odds.rough(to_mask(["As", "Ah"]), 0, 0, 2, 5) > 0.99 > 0.1 > odds.rough(to_mask(["7s", "2h"]), 0, 0, 2, 5)


def test_rough_estimate_uses_a_card_we_have_seen():
    """We hold kings on a board with a pair of nines. An ace of theirs only beats us with another ace
    or a nine, 5 of the 44 cards left. If we have seen a nine, they have three of a kind."""
    odds = OddsEngine(seed=3)
    mine, board = to_mask(["Ks", "Kh"]), to_mask(["9c", "9d", "4h", "2s", "7c"])
    assert odds.rough(mine, board, to_mask(["Ad"]), 2, 5) == pytest.approx(1 - 5 / 44)
    assert odds.rough(mine, board, to_mask(["9h"]), 2, 5) == 0.0
