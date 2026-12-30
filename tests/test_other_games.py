"""Does the toolkit really work for games with other cards? Tried on a practice game with four private
cards, exactly two of which must be used (tools/practice_game.py)."""
import filecmp
import itertools
import random
import types

import eval7
import numpy as np
import pytest

from arena import fast
from arena.games import REFERENCE
from arena.luck import chance
from arena.roster import file_for
from solver.ladder import measure_moves
from toolkit.actions import CHECK, Obs
from toolkit.advisor import Advisor
from toolkit.cards import CARD_BIT, FULL_DECK, to_cards, to_mask
from toolkit.config import FULL_EFFORT, LIMITS
from toolkit.evaluator import Showdown
from toolkit.knowledge import knowledge_for
from toolkit.odds import OddsEngine, odds_for, showdown_for
from toolkit.opponent import OpponentModel
from toolkit.ranges import Range
from toolkit.start_data import START_DATA
from toolkit.start_places import StartPlaces, all_kinds, kind_of, measure, places_from
from toolkit.start_table import StartTable
from toolkit.tracker import RangeTracker
from tools import practice_game
from variants.omaha import SneakPeekOmaha

DECK = list(CARD_BIT)
V = SneakPeekOmaha(LIMITS)
practice_game.make("omaha")


def two_and_three(hand, board):
    """The Omaha rule, worked out with the organisers' evaluator."""
    hand, board = [eval7.Card(c) for c in hand], [eval7.Card(c) for c in board]
    return max(eval7.evaluate([*two, *three]) for two in itertools.combinations(hand, 2) for three in itertools.combinations(board, 3))


def test_the_practice_game_differs_only_where_it_should():
    folder = practice_game.make("omaha")
    ours, theirs = (folder / "engine.py").read_text().splitlines(), (REFERENCE / "prelims" / "engine.py").read_text().splitlines()
    changed = [line for line in theirs if line not in ours]
    assert len(changed) == 3 and all("deal(2)" in c or "eval7.evaluate" in c for c in changed)
    for name in ("actions.py", "base.py", "runner.py", "states.py"):
        assert filecmp.cmp(folder / "bots" / "pkbot" / name, REFERENCE / "prelims" / "bots" / "pkbot" / name, shallow=False)


def test_whole_tables_for_hands_that_must_use_two_cards():
    """The quick way, which scores every pair of cards once per board, against one hand at a time."""
    rng, sd = random.Random(1), Showdown(use_hole=2)
    dealt = [rng.sample(DECK, 9) for _ in range(60)]
    hands, boards = (np.array([to_mask(d[a:b]) for d in dealt]) for a, b in ((0, 4), (4, 9)))
    for some in (hands, hands[:7], hands):          # it remembers the last hands, so ask in turns
        table = sd.table(some, boards)
        for h, b in rng.sample(list(itertools.product(range(len(some)), range(60))), 150):
            if not some[h] & boards[b]:
                assert table[b, h] == sd.score(sd.hole_parts(some[h:h + 1]), sd.board_parts(boards[b:b + 1]))[0]
    order = np.argsort([two_and_three(d[:4], d[4:]) for d in dealt])
    own = np.array([sd.table(hands, boards)[i, i] for i in range(60)])
    assert (np.diff(own[order]) >= 0).all()


@pytest.mark.parametrize("hole, kinds, hands", [(2, 169, 1326), (3, 1755, 22100), (4, 16432, 270725)])
def test_kinds_of_starting_hands(hole, kinds, hands):
    found, examples, count = all_kinds(hole)
    assert len(found) == kinds and count.sum() == hands and (kind_of(examples) == found).all()


def test_hands_that_differ_only_in_their_suits_are_equally_good():
    table, rng = StartPlaces.unpack(V.start_places), random.Random(2)
    for _ in range(50):
        hand, suits = rng.sample(DECK, 4), "cdhs"
        mixed = str.maketrans(suits, "".join(rng.sample(suits, 4)))
        both = np.array([to_mask(hand), to_mask([c[0] + c[1].translate(mixed) for c in hand])])
        assert len(set(table.places(both))) == 1


def test_stored_places_agree_with_dealt_out_equities():
    """Rank 40 random starting hands by their real chance against random hands. The stored places must
    rank them the same way, and the extremes must be right."""
    rng, odds, table = random.Random(3), OddsEngine(Showdown(2), seed=1), StartPlaces.unpack(V.start_places)
    hands = [to_mask(rng.sample(DECK, 4)) for _ in range(40)]
    equity = [odds.equity(h, 0, Range.start(4, FULL_DECK & ~h, rng=np.random.default_rng(i)), 5, max_s=1.0, target=0.012).value
              for i, h in enumerate(hands)]
    places = table.places(np.array(hands))
    rank = lambda x: np.argsort(np.argsort(x))
    assert np.corrcoef(rank(equity), rank(places))[0, 1] > 0.97
    best, worst = to_mask(["As", "Ks", "Ah", "Kh"]), to_mask(["2s", "2h", "2d", "7c"])
    assert table.places(np.array([best]))[0] > 0.99 and table.places(np.array([worst]))[0] < 0.02


def test_measured_places_are_right():
    """For two cards we know the answer: the fine table that Hold'em uses."""
    places, exact = places_from(2, *measure(2, 5, Showdown(), 12000, 1)), StartTable.unpack(START_DATA)
    assert np.abs(places - exact.places(all_kinds(2)[1])).mean() < 0.012


def test_stored_places_are_used():
    places = places_from(3, *measure(3, 5, Showdown(), 1500, 1))
    ready, hands = OddsEngine(seed=1), Range.start(3, FULL_DECK, rng=np.random.default_rng(5)).hands
    ready.prepare_start(3, 5, stored=StartPlaces.pack(3, places))
    kinds, _, _ = all_kinds(3)
    want = places[np.searchsorted(kinds, kind_of(hands))]
    assert ready.strengths(hands, 0, 5) == pytest.approx(want, abs=1 / 255)


def test_luck_uses_the_rules_of_the_game():
    rng = random.Random(4)
    for _ in range(8):
        cards = rng.sample(DECK, 12)
        a, b, board = cards[:4], cards[4:8], cards[8:]
        rivers = [c for c in DECK if c not in cards]
        scores = [(two_and_three(a, board + [r]), two_and_three(b, board + [r])) for r in rivers]
        want = np.mean([1.0 if x > y else 0.5 if x == y else 0.0 for x, y in scores])
        got = chance([to_mask(a), to_mask(b)], to_mask(board), 5, showdown_for(V), np.random.default_rng(1))
        assert got == pytest.approx(want)


def test_the_arena_takes_luck_out_by_the_rules_of_the_game(monkeypatch):
    asked, real = [], fast.luck_of_hand

    def watched(end, stack, rng, board_size, showdown):
        asked.append((board_size, showdown.use_hole))
        return real(end, stack, rng, board_size, showdown)
    monkeypatch.setattr(fast, "luck_of_hand", watched)
    for game in ("omaha", "prelims"):
        fast.play_match(game, file_for(game, "caller"), file_for(game, "random"), "luck-rules", hands=5)
    assert asked == [(5, 2)] * 5 + [(5, None)] * 5


def test_starting_hands_are_judged_by_the_stored_table():
    """A few random boards would be off by more than 10% of all hands."""
    knowledge, table = knowledge_for(V, odds_for(V, seed=1)), StartPlaces.unpack(V.start_places)
    start = types.SimpleNamespace(hand=["As", "Kd", "7h", "2c"], board=[], opp_cards=[])
    hands = knowledge.start(start).hands
    assert (knowledge.places_now(hands, start, FULL_EFFORT) == table.places(hands)).all()


def test_the_solver_can_measure_games_with_four_cards():
    """Every hand followed must move from one step to another in every round. Before the board the steps
    must come from the stored table: turn that table upside down, and good hands seem to get worse."""
    table = StartPlaces.unpack(V.start_places)
    upside_down = StartPlaces.pack(4, 1 - table.places(all_kinds(4)[1]))
    found = [measure_moves((0, 3, 4, 5), 4, 3, 1, hole=4, showdown=Showdown(2), runouts=4, start_places=p)
             for p in (V.start_places, upside_down)]
    stays_up = [counts[0][3, 3] / counts[0][3].sum() for counts in found]
    assert all(c.sum() == 3 * Range.SAMPLE for counts in found for c in counts)
    assert stays_up[0] > 0.3 > 0.2 > stays_up[1]


def test_a_shown_hand_outside_our_sample_is_judged_correctly():
    """With four cards we follow 2,000 of their 194,580 possible hands. The one they show is hardly ever
    among them and must not be mistaken for a neighbour in the list."""
    knowledge, rng = knowledge_for(V, odds_for(V, seed=1)), random.Random(6)
    for i in range(12):
        cards = rng.sample(DECK, 13)
        mine, theirs, board = cards[:4], to_mask(cards[4:8]), cards[8:]
        knowledge.start(types.SimpleNamespace(hand=mine))
        event = types.SimpleNamespace(board=board)
        knowledge.places_at(knowledge.everyone.without(to_mask(board)).hands, event, to_mask(mine), FULL_EFFORT)
        beaten = [two_and_three(cards[4:8], board) > two_and_three(to_cards(int(h)), board)
                  for h in rng.sample(list(knowledge.everyone.without(to_mask(board)).hands), 300)]
        assert knowledge.place_shown(theirs, event) == pytest.approx(np.mean(beaten), abs=0.09)


def test_rounds_beyond_the_table_use_its_last_row():
    """A game with more betting rounds than the table of values covers must still be playable."""
    class Long(SneakPeekOmaha):
        rounds = ("pre-flop", "one", "two", "three", "four", "river")
    obs = Obs(street="one", hand=("As",) * 4, board=("Kd",) * 3, opp_cards=(), my_stack=4900, opp_stack=4900, my_wager=0,
              opp_wager=0, pot=200, to_call=0, is_bb=False, kinds=frozenset(["check", "raise"]), raise_min=20, raise_max=4900,
              hand_num=1, hands_left=900, bankroll=0, time_bank=20.0, payoff=0, terminal=False)
    game, n = Long(LIMITS), 50
    them = RangeTracker(game, odds_for(game, seed=1), None, learn=OpponentModel(None, None))
    found = Advisor(game).values(obs, np.full(n, 1 / n), np.linspace(0, 1, n), np.linspace(1, 0, n), them)
    assert CHECK in dict(found) and all(np.isfinite(v) for _, v in found)
