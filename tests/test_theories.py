"""Two theories about the opponent: habits we learn, or the balanced strategy we solved."""
from dataclasses import replace

import numpy as np
import pytest

from arena import fast
from arena.roster import file_for
from tests.test_strategy import spot
from toolkit.actions import CALL, raise_to
from toolkit.behaviour import FACING, FREE, STRANGER, ActionModel
from toolkit.blueprint import Blueprint, Follower
from toolkit.cards import FULL_DECK, to_mask
from toolkit.config import LIMITS
from toolkit.odds import OddsEngine
from toolkit.ranges import Range
from toolkit.solution_data import SOLUTION
from toolkit.start_data import START_DATA
from toolkit.start_table import StartTable
from toolkit.tracker import RangeTracker
from variants.sneak_peek import SneakPeek

V = SneakPeek(LIMITS)
TABLE = Blueprint(SOLUTION)
PLACES = (np.arange(100) + 0.5) / 100


def limped(big_blind):
    """A follower after the small blind called and the big blind checked."""
    f = Follower(TABLE, V)
    first = spot("pre-flop", pot=30, owed=10, mine=4990, theirs=4980, wager=10)
    if big_blind:
        f.path = "ck"
    else:
        f.acted(first, CALL)
        f.path += "k"
    return f


def test_the_expert_is_asked_about_the_right_street():
    """First to act on a new street, nothing has happened there yet. The table must still be
    asked about this street and not about the one before."""
    f, flop = limped(big_blind=True), spot("flop", pot=40, big_blind=True)
    bets = f.after_waiting(flop, PLACES)
    menu, chances = TABLE.menu(1, "ck", "k"), TABLE.chances(1, "ck", "k", TABLE.between(PLACES))
    assert bets == pytest.approx(1 - chances[:, menu.index("check")])
    (fold, call), = limped(big_blind=True).after_bets(flop, PLACES, [30])
    assert ((fold + call > 0) & (fold + call <= 1 + 1e-9)).all()
    assert fold[0] > 0.5 > 0.05 > fold[-1]                      # an expert folds weak hands, not strong ones


def test_bigger_bets_make_an_expert_fold_more():
    flop, sizes = spot("flop", pot=40, big_blind=True), (20, 40, 4980)
    answers = limped(True).after_bets(flop, PLACES, sizes)
    folds = [fold.mean() for fold, _ in answers]
    assert folds == sorted(folds) and folds[-1] > folds[0] + 0.1
    for to, (fold, _) in zip(sizes, answers):                   # all at once is the same as one by one
        assert (limped(True).after_bets(flop, PLACES, [to])[0][0] == fold).all()


def tracker(**theories):
    odds = OddsEngine(table=StartTable.unpack(START_DATA), seed=1)
    return RangeTracker(V, odds, ActionModel(), **({"expert": Follower(TABLE, V)} | theories))


def test_the_range_is_a_mixture_of_all_theories():
    t, obs = tracker(), spot("pre-flop", pot=30, owed=10, mine=4990, theirs=4980, wager=10)
    t.start(obs)
    n = len(t.everyone)
    t.ranges = [Range(t.everyone.hands, w / w.sum()) for w in (np.ones(n), np.linspace(0, 2, n))]
    for sure in ([0.0, -3.0], [0.0, 0.0], [0.0, 3.0]):
        t._now = np.array(sure)
        belief = np.exp(sure) / np.exp(sure).sum()
        assert t.beliefs == pytest.approx(belief)
        assert t.range.weights == pytest.approx(sum(b * r.weights for b, r in zip(belief, t.ranges)))
        assert t.range.weights.sum() == pytest.approx(1.0)


def test_strangers_are_judged_by_the_usual_mix():
    t = tracker()
    t.start(spot("pre-flop"))
    assert [t.belief(n) for n in ("habits", "expert")] == pytest.approx([t.AT_FIRST[n] for n in ("habits", "expert")])
    assert t.belief("no such theory") == 0.0


def test_predictions_follow_the_theory_we_believe():
    obs = spot("flop", pot=40, big_blind=True)
    t = tracker()
    t.start(replace(obs, street="pre-flop"))
    t.theories[1].follower.path = "ck"
    places = t.knowledge.places(t.everyone.hands, 0, to_mask(obs.hand))
    price = 30 / 70
    habit = ActionModel().chances(FACING, places, price)["fold"]
    expert = Follower(TABLE, V)
    expert.path = "ck"
    expert = expert.after_bets(obs, places, [30])[0][0]
    ask = lambda **more: t.if_we_bet(obs, [30], places, np.array([price]), np.array([True]), **more)["fold"][0]
    answers = {}
    for sure in (-30.0, 0.0, 30.0):
        t._now = np.array([0.0, sure])
        answers[sure] = ask()
    assert answers[-30.0] == pytest.approx(habit, abs=1e-6) and answers[30.0] == pytest.approx(expert, abs=1e-6)
    assert answers[0.0] == pytest.approx((habit + expert) / 2, abs=1e-6)
    # In a situation we only imagine, the expert's place in the table would be the wrong one.
    t._now = np.array([0.0, 30.0])
    assert ask(ahead=True) == pytest.approx(habit, abs=1e-6)


def test_where_the_table_ends_the_habits_answer():
    """After a line the table has never seen, the expert has no opinion and must not distort the rest."""
    obs = spot("flop", pot=40, big_blind=True)
    t = tracker()
    t.start(replace(obs, street="pre-flop"))
    t.theories[1].follower.path = "ck"
    t.theories[1].follower.lost = True
    t._now = np.array([0.0, 2.0])
    places = t.knowledge.places(t.everyone.hands, 0, to_mask(obs.hand))
    prices, free = np.array([0.3, 0.5]), np.array([True, False])
    ours, habit = t.if_we_bet(obs, [20, 40], places, prices, free), ActionModel().chances(FACING, places, prices, free)
    assert all(ours[kind] == pytest.approx(habit[kind]) for kind in habit)
    assert (ours["raise"][1] == 0).all()                # all-in: they can't raise


def test_nobody_is_expected_to_raise_an_all_in():
    """The table's share of raises must go to folds and calls if we have put someone all-in."""
    obs = spot("flop", pot=40, big_blind=True)
    t = tracker()
    t.start(replace(obs, street="pre-flop"))
    t.theories[1].follower.path = "ck"
    places = t.knowledge.places(t.everyone.hands, 0, to_mask(obs.hand))
    for free in (True, False):
        found = t.theories[1].if_we_bet(obs, [40], places, np.array([0.5]), np.array([free]))
        assert sum(found.values())[0] == pytest.approx(np.ones(len(places)), abs=1e-6)
        assert (found["raise"][0].max() > 0.05) == free


def test_in_a_hurry_unlikely_theories_are_not_asked(monkeypatch):
    obs = spot("flop", pot=40, big_blind=True)
    t = tracker()
    t.start(replace(obs, street="pre-flop"))
    t.theories[1].follower.path = "ck"
    places = t.knowledge.places(t.everyone.hands, 0, to_mask(obs.hand))
    asked = []
    monkeypatch.setattr(t.theories[1].follower, "after_bets", lambda *args: asked.append(1) or [None])
    for hurry, sure, times in ((False, -3.0, 1), (True, -3.0, 1), (True, 0.0, 2)):
        t.hurry, t._now = hurry, np.array([0.0, sure])
        t.if_we_bet(obs, [30], places, np.array([0.4]), np.array([True]))
        assert len(asked) == times


def test_one_action_never_settles_the_question():
    t = tracker()
    t.start(spot("pre-flop"))
    before = t._now[1]
    t._weigh([1e-12, 1.0])
    assert 0 < t._now[1] - before <= 1.5
    for _ in range(50):
        t._weigh([1e-12, 1.0])
    assert t._now[1] == t.MOST                  # and we always stay ready to be surprised
    t._weigh([1.0, None])
    assert t._now[1] == t.MOST                  # no answer, no change


BLUEPRINT = "bots.blueprint_bot:BlueprintBot"


def belief_after_100_hands(opponent, theory, monkeypatch):
    """Average over 4 times 200 hands, leaving out the first 100 of each."""
    seen, real = [], fast.new_player

    def spy(entry, seed):
        player = real(entry, seed)
        if "@REDUCED" in str(entry):
            tracker = player.strategy.tracker
            finish = tracker.finish

            def after(obs):
                finish(obs)
                chance = np.exp(tracker._usual + tracker._learned)
                seen.append({t.name: c / chance.sum() for t, c in zip(tracker.theories, chance)}[theory])
            tracker.finish = after
        return player
    monkeypatch.setattr(fast, "new_player", spy)
    core, other = f"{file_for('prelims', 'bots.core:Core')}@REDUCED", f"{file_for('prelims', opponent)}@MINIMAL"
    for i in range(4):
        fast.play_match("prelims", core, other, f"theory{i}", hands=200)
    monkeypatch.setattr(fast, "new_player", real)
    assert len(seen) == 800
    return np.mean(np.reshape(seen, (4, 200))[:, 100:])


@pytest.mark.parametrize("opponent, low, high", [(BLUEPRINT, 0.55, 1.0), ("caller", 0.0, 0.2), ("pot_odds", 0.0, 0.25),
                                                 ("maniac", 0.0, 0.2)])
def test_it_tells_balanced_players_from_others(opponent, low, high, monkeypatch):
    assert low <= belief_after_100_hands(opponent, "expert", monkeypatch) <= high


def test_a_deceiver_cannot_turn_our_learning_against_us():
    """This opponent folds to everything until we have learned to bluff it, then calls and raises
    as if nothing had happened, and starts over once we have adjusted. Learning must not cost us
    the match, and even the hands right after each change of style must not be a disaster."""
    core, liar = f"{file_for('prelims', 'bots.core:Core')}@MINIMAL", f"{file_for('prelims', 'deceiver')}@MINIMAL"
    results = np.array([fast.play_match("prelims", core, liar, f"liar{i}")["payoffs"] for i in range(4)])
    assert (results.sum(axis=1) > 0).all()
    cycle = np.arange(1000) % 320
    just_changed = (cycle >= 200) & (cycle < 230)
    assert results[:, just_changed].mean() > -100       # under a tenth of what one lost all-in per 5 hands would cost
