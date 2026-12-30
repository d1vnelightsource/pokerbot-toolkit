"""The CFR solver against games with known answers, and the tables made from it."""
import random

import numpy as np
import pytest

from solver.cfr import Solver, kuhn, leduc
from solver.ladder import ladder_game, measure_moves, moves_from
from toolkit.blueprint import Blueprint, Follower
from toolkit.reader import OpponentReader
from toolkit.actions import Action
from toolkit.solution_data import SOLUTION
from toolkit.worth_data import WORTH
from tests.test_legalise import _random_move
from tools.solve import tables, worth_curves


@pytest.fixture(scope="module")
def small():
    """A coarse ladder game: eight steps, few boards. Enough to test the machinery."""
    moves = [moves_from(c) for c in measure_moves((0, 3, 4, 5), 8, 24, 1, runouts=40)]
    return Solver(ladder_game(moves)).run(120)


def test_kuhn_poker_has_the_known_value():
    s = Solver(kuhn()).run(2000)
    assert s.value() == pytest.approx(-1 / 18, abs=0.0005)
    assert s.exploitability() < 0.004


def test_leduc_poker_has_the_known_value():
    s = Solver(leduc()).run(1500)
    assert s.value() == pytest.approx(-0.0856, abs=0.0005)
    assert s.exploitability() < 0.006


def test_kuhn_strategy_is_the_textbook_one():
    """Second player: always call with the king, never with the jack, a third of the time with
    the queen; bluff with the jack a third of the time."""
    s = Solver(kuhn()).run(4000)
    nodes = {n.path: (n, s.average(0, n)[0]) for n in s.rounds[0]["nodes"]}
    facing, checked = nodes["0"], nodes["k"]
    call = facing[0].actions.index("call")
    assert facing[1][:, call] == pytest.approx([0, 1 / 3, 1], abs=0.03)
    assert checked[1][:, 1] == pytest.approx([1 / 3, 0, 1], abs=0.03)


def test_more_steps_make_the_ladder_strategy_safer():
    """The property that failed when players were allowed to forget the betting."""
    moves = [moves_from(c) for c in measure_moves((0, 3, 4, 5), 8, 24, 1, runouts=40)]
    s, seen = Solver(ladder_game(moves)), []
    for steps in (40, 80, 160):
        s.run(steps - s.steps)
        seen.append(s.exploitability())
    assert seen[0] > seen[1] > seen[2] and seen[2] < 0.5 * seen[0]


def test_moves_keep_every_step_equally_full():
    """Places are spread evenly on every street, so the ladder must stay evenly filled."""
    for counts, last in zip(measure_moves((0, 3, 4, 5), 10, 200, 3, runouts=100), (False, False, True)):
        # On the river many hands tie and share a place, so the steps can't be exactly equal.
        assert counts.sum(axis=0) / counts.sum() == pytest.approx(np.full(10, 0.1), abs=0.025 if last else 0.004)
        moves = moves_from(counts)
        assert moves.sum(axis=1) == pytest.approx(np.ones(10))
        means = moves @ np.arange(10)
        assert (np.diff(means) > -0.3).all() and means[-1] > means[0] + 3   # strong hands mostly stay strong


def test_tables_survive_packing(small):
    rounds = tables(small, rare=0.0)
    back = Blueprint(Blueprint.pack(rounds))
    node = small.rounds[1]["nodes"][0]
    for i, name in enumerate(small.rounds[1]["names"]):
        want = np.round(small.average(1, node)[i] * 15)
        got = back.rounds[1]["table"][back.rounds[1]["situations"][name], 0, :, :len(node.actions)]
        assert (got == want).all()
    chances = back.chances(0, "", "", back.between(np.linspace(0, 1, 50)))
    assert chances.sum(axis=1) == pytest.approx(np.ones(50))


def test_value_curves_make_sense(small):
    for curves in (WORTH, worth_curves(small)):
        for (rounds, last), curve in curves.items():
            curve = np.array(curve)
            assert len(curve) == 21 and (np.diff(curve) >= 0).all() and curve[0] < 0.1
            both = (np.array(curves[rounds, True]) + curves[rounds, False]) / 2
            assert (both[1:9] < np.arange(1, 9) / 20).all()     # weak hands get less than their equity
            assert (both[16:20] > np.arange(16, 20) / 20).all() # ... and strong ones more
        for rounds in (1, 2, 3):                            # acting last is better, on average
            assert sum(curves[rounds, True][2:17]) > sum(curves[rounds, False][2:17])


def test_values_are_those_at_the_end_of_a_round(small):
    """What both players expect adds up to the pot. And as the values are those before the next
    deal, an even hand must be worth clearly more than an even hand after it, because it can
    still improve and strong hands gain the most. Mixing the two up made us fold far too much."""
    rows = small.round_values()
    for r in (1, 2, 3):
        total = [np.average(rows[(rows[:, 0] == r) & (rows[:, 1] == p)][:, 4],
                            weights=rows[(rows[:, 0] == r) & (rows[:, 1] == p)][:, 5]) for p in (0, 1)]
        assert sum(total) == pytest.approx(1.0, abs=1e-6)
    # Before the flop there are eight strength steps, so at most eight different equities.
    first = rows[(rows[:, 0] == 1) & (rows[:, 1] == 0)]
    assert first[:, 3].min() > 0.2 and first[:, 3].max() < 0.85      # nobody is far ahead yet
    assert WORTH[3, True][10] + WORTH[3, False][10] == pytest.approx(1.0, abs=0.08)


def test_real_hands_can_be_followed_through_the_table(prelims):
    """The table's menu must always fit the real situation: check when free, fold or call when not."""
    random.seed(21)
    rng, blueprint = random.Random(22), Blueprint(SOLUTION)
    asked = answered = 0
    for hand in range(1500):
        s, me = prelims.new_hand(), hand % 2
        reader, follower = OpponentReader(prelims.variant), Follower(blueprint, prelims.variant)
        while type(s).__name__ == "GameState":
            view = prelims.view(s)
            move = _random_move(prelims, s, view, rng)
            if s.dealer % 2 == me:
                obs = prelims.variant.observe(prelims.info(), view)
                for event in reader.read(obs):
                    follower.saw(event)
                if "bid" in obs.kinds:
                    action = Action("bid", 0)
                else:
                    asked += 1
                    menu = follower._menu() if follower.street == obs.street else None
                    policy = follower.policy(obs, 0.5)
                    if policy:
                        answered += 1
                        assert sum(c for _, c in policy) <= 1.0001
                        assert {a.kind for a, _ in policy} <= set(obs.kinds)
                        assert all(obs.raise_min <= a.value <= obs.raise_max for a, _ in policy if a.kind == "raise")
                        if menu:
                            assert ("check" in menu) == (obs.to_call == 0)
                    kind = {"ActionRaise": "raise", "ActionCall": "call", "ActionCheck": "check"}[type(move).__name__]
                    action = Action(kind, getattr(move, "amount", None))
                reader.acted(obs, action)
                follower.acted(obs, action)
            s = s.apply_action(move)
    assert answered / asked > 0.6           # random play often strays far beyond any table
