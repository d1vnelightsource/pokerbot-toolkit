"""The adviser's arithmetic, the opponent model and the brakes on it."""
import random
from dataclasses import replace

import numpy as np
import pytest

from toolkit.actions import CALL, CHECK, FOLD, Obs, raise_to
from toolkit.advisor import Advisor, Tuning
from toolkit.behaviour import (CENTRES, FACING, FIRST_FACING, FREE, OPEN, STEPS, STRANGER, ActionModel, Habit, betting_cut,
                               folding_cuts)
from toolkit.cards import FULL_DECK, to_mask
from toolkit.config import LIMITS
from toolkit.odds import OddsEngine
from toolkit.opponent import OpponentModel
from toolkit.ranges import Range
from toolkit.reader import Seen
from toolkit.start_data import START_DATA
from toolkit.start_table import StartTable
from variants.sneak_peek import SneakPeek

V = SneakPeek(LIMITS)


def spot(street="river", pot=200, owed=0, mine=4900, theirs=4900, big_blind=False, wager=0):
    kinds = {"fold", "call"} if owed else {"check"}
    if mine > owed and theirs > 0:
        kinds.add("raise")
    low = min(mine + wager, wager + owed + max(owed, 20))
    return Obs(street, ("As", "Ad"), (), (), mine, theirs, wager, wager + owed, pot, owed, big_blind,
               frozenset(kinds), low, min(mine + wager, theirs + wager + owed), 1, 1000, 0, 20.0, 0, False)


class Habits:
    """The adviser's view of an opponent who simply follows an ActionModel."""

    def __init__(self, model):
        self.model = model

    def if_we_wait(self, obs, places, free):
        return self.model.chances(FREE, places, 0.0, free)["bet"]

    def if_we_bet(self, obs, to, places, price, free, ahead=False):
        return self.model.chances(FACING, places, price, free)

    def usual_bet(self, obs):
        return self.model.habits[FREE].size


def value_of(found, kind, value=None):
    return next(v for a, v in found if a.kind == kind and (value is None or a.value == value))


# --- our chance against each hand ------------------------------------------------------------------

@pytest.mark.parametrize("cards", [4, 5])
def test_chance_against_each_hand_is_exact_late(cards):
    """On the turn and river: the same as working out each opponent hand on its own."""
    rng, odds = random.Random(cards), OddsEngine(seed=1)
    deck = [r + s for r in "23456789TJQKA" for s in "cdhs"]
    dealt = rng.sample(deck, 2 + cards)
    mine, board = to_mask(dealt[:2]), to_mask(dealt[2:])
    hands = Range.start(2, FULL_DECK & ~(mine | board)).hands
    each = odds.against_each(mine, board, hands, 5, runouts=48, max_s=10)
    for i in rng.sample(range(len(hands)), 25):
        alone = odds.equity(mine, board, Range(hands[i:i + 1], np.ones(1)), 5, max_s=10)
        assert alone.method == "exact" and each[i] == pytest.approx(alone.value, abs=1e-9)


def test_chance_against_each_hand_before_the_board_comes_from_the_table():
    odds = OddsEngine(table=StartTable.unpack(START_DATA), seed=1)
    mine = to_mask(["As", "Ah"])
    opp = Range.start(2, FULL_DECK & ~mine)
    each = odds.against_each(mine, 0, opp.hands, 5)
    assert float(each @ opp.weights) == pytest.approx(0.852, abs=0.003)      # aces against a random hand
    assert each[opp.hands == to_mask(["Ks", "Kh"])][0] == pytest.approx(0.82, abs=0.02)


# --- expected values ----------------------------------------------------------------------------------

EVEN = np.full(100, 0.01)
PLACES = (np.arange(100) + 0.5) / 100
ALWAYS_CALLS = Habits(ActionModel({**STRANGER, FACING: Habit(0.0001, 0.0, 1.0, 0.2, folds=0.0)}, 0.0))


def test_values_on_the_river_by_hand():
    """We beat 70 of 100 equally likely hands, and they never fold or raise."""
    wins = (PLACES < 0.7) * 1.0
    found = Advisor(V, Tuning(sizes=(0.5,))).values(spot(pot=200), EVEN, PLACES, wins, ALWAYS_CALLS)
    assert value_of(found, "check") == pytest.approx(0.7 * 200)
    # Bet 100: win 300 seventy times in a hundred, lose our 100 otherwise.
    assert value_of(found, "raise", 100) == pytest.approx(0.7 * 400 - 100, abs=0.5)
    facing = Advisor(V, Tuning(sizes=())).values(spot(pot=300, owed=100), EVEN, PLACES, wins, ALWAYS_CALLS)
    assert value_of(facing, "fold") == 0
    assert value_of(facing, "call") == pytest.approx(0.7 * 400 - 100)


def test_folding_chances_are_worth_chips():
    """They fold exactly half the time to a pot-sized bet: a hopeless bluff breaks even."""
    half = Habits(ActionModel({**STRANGER, FACING: Habit(0.0001, 0.0, 1.0, 0.2, folds=1.0)}, 0.0))
    found = Advisor(V, Tuning(sizes=(1.0,))).values(spot(pot=200), EVEN, PLACES, np.zeros(100), half)
    assert value_of(found, "raise", 200) == pytest.approx(0.0, abs=1.0)
    timid = Habits(ActionModel({**STRANGER, FACING: Habit(0.0001, 0.0, 1.0, 0.2, folds=1.6)}, 0.0))
    found = Advisor(V, Tuning(sizes=(1.0,))).values(spot(pot=200), EVEN, PLACES, np.zeros(100), timid)
    assert value_of(found, "raise", 200) == pytest.approx(0.8 * 200 - 0.2 * 200, abs=2.0)


def test_sensible_choices_in_clear_spots():
    advisor, model, rng = Advisor(V), Habits(ActionModel()), random.Random(1)

    def usual(obs, equity):
        wins = np.clip((equity - PLACES) * 50 + 0.5, 0, 1)       # we beat this share of their hands
        found = advisor.values(obs, EVEN, PLACES, wins, model)
        picks = [advisor.choose(found, obs.pot + obs.to_call, rng).kind for _ in range(200)]
        return max(set(picks), key=picks.count)
    for street in V.rounds[1:]:
        assert usual(spot(street), 0.98) == "raise"                      # the best hand bets
        assert usual(spot(street, pot=300, owed=100), 0.02) != "call"    # the worst never just calls
        assert usual(spot(street, pot=300, owed=100), 0.75) in ("call", "raise")
    assert usual(spot("river", pot=5100, owed=4900, mine=4900, theirs=0), 0.35) == "fold"
    assert usual(spot("river", pot=5100, owed=4900, mine=4900, theirs=0), 0.65) == "call"


def test_close_options_are_mixed_and_bad_ones_never_played():
    """With a pot of 100, options within a few chips are mixed, the better one more often."""
    advisor, rng = Advisor(V, Tuning(shaky=0.03)), random.Random(3)
    picks = [advisor.choose([(CHECK, 100.0), (raise_to(50), 99.0), (CALL, 80.0)], 100, rng) for _ in range(4000)]
    assert picks.count(CALL) == 0
    assert picks.count(CHECK) / 4000 == pytest.approx(1 / (1 + np.exp(-1 / 3)), abs=0.03)


def test_later_betting_favours_strong_hands_and_vanishes_when_all_in():
    advisor = Advisor(V)
    check = lambda street, equity, **rest: value_of(advisor.values(
        spot(street, pot=200, **rest), EVEN, PLACES, np.full(100, equity), Habits(ActionModel())), "check")
    fair = lambda equity: equity * 200
    assert check("flop", 0.9) > 1.2 * fair(0.9) and check("flop", 0.3) < 0.95 * fair(0.3)
    assert check("river", 0.9) == pytest.approx(0.9 * 200)
    assert check("flop", 0.9, mine=0, theirs=0) == pytest.approx(0.9 * 200)
    assert check("flop", 0.5) > check("flop", 0.5, big_blind=True)      # acting last is worth something


# --- learning about the opponent --------------------------------------------------------------------------

def seen(spot, kind, price=0.0, size=0.75):
    return Seen("flop", kind, 0, size, price, (), True, spot, False)


def test_starts_as_a_typical_stranger_and_moves_slowly():
    m, usual = OpponentModel(), ActionModel()
    for name, habit in STRANGER.items():
        for price in ([1 / 3] if name == OPEN else [0.35, 0.5, 0.66] if habit.folds else [0.0]):
            ours, typical = m.model.chances(name, PLACES, price), usual.chances(name, PLACES, price)
            assert all(ours[kind] == pytest.approx(typical[kind], abs=0.05) for kind in typical), (name, price)
    before = m.model.habits[FREE].often
    m.saw(seen(FREE, "bet"))
    after = m.model.habits[FREE].often
    assert before < after < before + 0.06       # one bet is not a habit
    assert all(m.model.habits[spot] == m._habit(spot) for spot in STRANGER)     # and nothing is out of date
    for _ in range(5):
        earlier = m.model.habits[FREE].often
        m.saw(seen(FREE, "bet"))
        assert m.model.habits[FREE].often > earlier     # every further one counts at once
    m.saw_hand(seen(FREE, "bet"), 0.1)
    assert m.model.habits[FREE] == m._habit(FREE)


@pytest.mark.parametrize("bets, folds", [(0.10, 0.2), (0.40, 1.0), (0.80, 1.8)])
def test_learns_the_true_habits(bets, folds):
    rng, m = random.Random(5), OpponentModel()
    for _ in range(600):
        m.saw(seen(FREE, "bet" if rng.random() < bets else "check"))
        m.saw(seen(FACING, "fold" if rng.random() < folds * 0.4 else "call", price=0.4))
        m.hand_over()
    assert m.model.chances(FREE, PLACES)["bet"].mean() == pytest.approx(bets, abs=0.08)
    answer = m.model.chances(FACING, PLACES, 0.4)
    assert (answer["fold"].sum() / (100 - answer["raise"].sum())) == pytest.approx(folds * 0.4, abs=0.08)


def folding(model, spot, price):
    answer = model.chances(spot, PLACES, price)
    return answer["fold"].sum() / (100 - answer["raise"].sum())


def test_learns_that_some_players_fold_to_anything():
    """Seen only against big raises, which they nearly always fold to. Then a small raise will mostly
    do as well, and costs us a third. A normal player calls it."""
    timid = OpponentModel()
    for i in range(60):
        timid.saw(seen(FIRST_FACING, "fold" if i % 12 else "call", price=0.6))
        timid.hand_over()
    assert folding(timid.model, FIRST_FACING, 0.6) > 0.8
    assert folding(timid.model, FIRST_FACING, 0.34) > 0.45
    assert folding(ActionModel(), FIRST_FACING, 0.34) < 0.05


def test_learns_who_cares_about_the_price():
    careful, stubborn = OpponentModel(), OpponentModel()
    for i in range(400):
        price = 0.3 if i % 2 else 0.6
        careful.saw(seen(FACING, "fold" if price > 0.5 and i % 10 < 9 else "call", price=price))
        stubborn.saw(seen(FACING, "fold" if i % 20 < 9 else "call", price=price))
        for m in (careful, stubborn):
            m.hand_over()
    gap = lambda m: folding(m.model, FACING, 0.6) - folding(m.model, FACING, 0.3)
    assert gap(careful) > 0.55 and gap(stubborn) < 0.25


def test_the_better_we_know_them_the_sharper_the_picture():
    """Someone who raises back a fifth of the time does it with their best fifth, not with a fifth of
    everything. Getting this wrong made us call all-ins with hands like king-four."""
    m = OpponentModel()
    for i in range(150):
        m.saw(seen(FIRST_FACING, "raise" if i % 5 == 0 else "fold", price=0.5))
        m.hand_over()
    raises = m.model.chances(FIRST_FACING, PLACES, 0.5)["raise"]
    assert raises.mean() == pytest.approx(0.2, abs=0.03)
    assert raises[90:].mean() > 0.9 and raises[40:70].mean() < 0.15
    stranger = ActionModel().chances(OPEN, PLACES, 1 / 3)["raise"]
    known = OpponentModel()
    for i in range(150):
        known.saw(seen(OPEN, "raise" if i % 9 < 4 else "call", price=1 / 3))
        known.hand_over()
    known = known.model.chances(OPEN, PLACES, 1 / 3)["raise"]
    gradual = lambda curve: ((curve > 0.1) & (curve < 0.9)).mean()
    assert known.mean() == pytest.approx(stranger.mean(), abs=0.05) and gradual(known) < 0.5 * gradual(stranger)


def test_showdowns_tell_bluffers_from_honest_players():
    honest, bluffer = OpponentModel(), OpponentModel()
    for i in range(120):                        # both bet one time in three
        for m, place in ((honest, 0.9), (bluffer, 0.1 if i % 2 else 0.9)):
            m.saw(seen(FREE, "check" if i % 3 else "bet"))
            if i % 3 == 0:
                m.saw_hand(seen(FREE, "bet"), place)
            m.hand_over()
    s = np.array([0.1, 0.9])
    weak_honest, weak_bluffer = (m.model.chances(FREE, s)["bet"][0] for m in (honest, bluffer))
    assert weak_bluffer > 3 * weak_honest


# --- their hands are not spread evenly: weak ones have been folded earlier --------------------------------

GOOD = np.array([0.4, 0.6, 0.8, 1.0, 1.2, 1.2, 1.2, 1.2, 1.2, 1.2]).repeat(2) / 20      # few weak hands left


@pytest.mark.parametrize("often", [0.05, 0.3, 0.7, 0.95])
@pytest.mark.parametrize("width", [0.1, 0.5])
def test_curves_fit_any_spread_of_hands(often, width):
    """Over the hands they really have, the average must come out right. For an even spread, the curves must
    be the same as without knowing the spread."""
    even, base = np.full(STEPS, 1 / STEPS), Habit(often=often, low=0.02, high=0.98, width=width, folds=1.0, fold_width=width)
    for crowd in (even, GOOD):
        habit = replace(base, bet_cut=betting_cut((often - 0.02) / 0.96, width, crowd), fold_cuts=folding_cuts(width, crowd))
        assert habit.aggression(CENTRES) @ crowd == pytest.approx(often, abs=0.025)
        for price in (0.1, 0.4, 0.8):
            assert habit.folding(CENTRES, price) @ crowd == pytest.approx(price, abs=0.025)
            assert habit.folding(np.array([1.0]), price)[0] < 0.02          # the best hands never fold
        if crowd is even:
            assert np.abs(habit.aggression(PLACES) - base.aggression(PLACES)).max() < 0.06
            assert np.abs(habit.folding(PLACES, 0.4) - base.folding(PLACES, 0.4)).max() < 0.06


def player(model, bets_from, hands=400, shows=0.0, traps=0.0, seed=1):
    """Someone who bets every hand from this place upwards, and whose hands are spread like GOOD."""
    rng = np.random.default_rng(seed)
    places = CENTRES.repeat(5)
    for place in rng.choice(CENTRES, hands, p=GOOD):
        event = seen(FREE, "bet" if place > bets_from and rng.random() >= traps else "check")
        model.saw(event)
        model.met(event, places, GOOD.repeat(5) / 5)
        if rng.random() < shows:
            model.saw_hand(event, place)
        model.hand_over()
    return model.model.chances(FREE, PLACES)["bet"]


@pytest.mark.parametrize("cut", [0.6, 0.75])
def test_the_cut_is_found_although_their_hands_are_better_than_average(cut):
    """They bet the best quarter of all hands. Because they have few weak ones left, that is a third of the
    time, and it was once mistaken for the best third of all hands. Average over several such players."""
    def found(crowds):
        cuts = []
        for seed in range(12):
            model = OpponentModel()
            model.CROWDS = crowds
            cuts.append(PLACES[np.argmin(np.abs(player(model, cut, shows=0.3, seed=seed) - 0.5))])
        return np.mean(cuts)
    assert found(True) == pytest.approx(cut, abs=0.02) and found(False) < cut - 0.03


def test_showdowns_tell_who_always_bets_his_best_hands():
    eager, sly = player(OpponentModel(), 0.7, shows=0.3), player(OpponentModel(), 0.7, shows=0.3, traps=0.6)
    assert eager[-1] > 0.93 and sly[-1] < 0.75          # he bets 40% of them; we give up our first guess slowly
    assert (eager[:50] < 0.1).all()


def test_a_change_of_style_is_noticed():
    m = OpponentModel()
    for _ in range(400):
        m.saw(seen(FREE, "check"))
        m.hand_over()
    assert m.model.habits[FREE].often < 0.06
    for _ in range(150):
        m.saw(seen(FREE, "bet"))
        m.hand_over()
    assert m.model.habits[FREE].often > 0.4


def test_nothing_they_do_pushes_us_past_the_limits():
    """Whatever they show for however long, every estimate stays inside its limits."""
    for kind, price in (("fold", 0.4), ("call", 0.4), ("raise", 0.4)):
        m = OpponentModel()
        for _ in range(3000):
            m.saw(seen(FACING, kind, price))
            m.saw(seen(FREE, "bet"))
            m.saw_hand(seen(FREE, "bet"), 0.05)
            m.hand_over()
        for name, habit in m.model.habits.items():
            assert m.LIMITS["often"][0] <= habit.often <= m.LIMITS["often"][1]
            assert habit.folds == 0 or m.LIMITS["slope"][0] <= habit.folds <= m.LIMITS["slope"][1]
            usual = habit.folds * (m.USUAL_PRICE - habit.cheap)
            assert habit.folds == 0 or m.LIMITS["folds"][0] - 1e-9 <= usual <= m.LIMITS["folds"][1] + 1e-9
            assert 0 <= habit.low <= habit.often <= habit.high <= 1
        best = np.array([1.0])                  # nobody is ever expected to fold the best hand
        assert m.model.chances(FACING, best, 0.4)["fold"][0] < 0.001


# --- judging sizes and limps ---------------------------------------------------------------------

def test_the_usual_size_of_a_player_says_nothing():
    """A big bet from someone who always bets big is no news. From someone who doesn't, it is."""
    always_big, usually_small = OpponentModel(), OpponentModel()
    for _ in range(30):
        always_big.saw(seen(FREE, "bet", size=2.0))
        usually_small.saw(seen(FREE, "bet", size=0.5))
    big = seen(FREE, "bet", size=2.0)
    tell = {}
    for name, m in (("always big", always_big), ("usually small", usually_small)):
        tell[name] = m.model.likelihood(big, PLACES) / m.model.chance_of(big, PLACES)
    assert tell["always big"] == pytest.approx(np.ones(100), abs=0.15)
    assert tell["usually small"][-1] > 3 * tell["usually small"][0]


def test_one_all_in_does_not_count_as_a_usual_size():
    m = OpponentModel()
    m.saw(seen(FREE, "bet", size=60.0))
    assert m.model.habits[FREE].size < 1.7


def test_limping_into_a_raiser_is_worth_less():
    """After a limp the big blind may raise. Against one who always does, a weak hand should not limp."""
    obs = spot("pre-flop", pot=30, owed=10, mine=4990, theirs=4980, wager=10)
    assert not V.call_ends_round(obs) and V.call_ends_round(replace(obs, opp_wager=60, to_call=50))
    assert V.call_ends_round(replace(obs, is_bb=True, opp_wager=60)) and V.call_ends_round(spot("flop", owed=50))
    limp = {}
    for name, often in (("passive", 0.02), ("raiser", 0.90)):
        them = Habits(ActionModel({**STRANGER, FREE: Habit(often, 0.01, 1.0, 0.7)}))
        limp[name] = value_of(Advisor(V).values(obs, EVEN, PLACES, np.full(100, 0.3), them), "call")
    assert limp["passive"] > 0 > limp["raiser"]


def test_a_strong_hand_may_check_to_raise():
    """Against someone who bets every time we check but folds a lot when we bet first, the best hand
    earns more by checking, and thinking ahead to our raise adds to that."""
    wild = Habits(ActionModel({**STRANGER, FREE: Habit(0.9, 0.85, 1.0, 0.5, size=1.0), FACING: Habit(0.02, 0.0, 0.2, 0.2, folds=1.5)}))
    obs, wins = spot("river", pot=200, big_blind=True), np.full(100, 0.97)
    with_raise = Advisor(V, Tuning(ahead=True)).values(obs, EVEN, PLACES, wins, wild)
    without = Advisor(V, Tuning(ahead=False)).values(obs, EVEN, PLACES, wins, wild)
    assert value_of(with_raise, "check") > value_of(without, "check") + 10
    assert value_of(with_raise, "check") > max(v for a, v in with_raise if a.kind == "raise")
    hopeless = np.full(100, 0.0)
    assert value_of(Advisor(V, Tuning(ahead=True)).values(obs, EVEN, PLACES, hopeless, Habits(ActionModel({**STRANGER, FREE: Habit(0.9, 0.85, 1.0, 0.5), FACING: Habit(0.02, 0.0, 0.2, 0.2, folds=0.1)}))), "check") == pytest.approx(0.0, abs=3)


def test_the_situation_we_imagine_is_a_legal_one():
    then = Advisor(V)._after_their_bet(spot("flop", pot=200, big_blind=True, mine=4900, theirs=4900), 0, 150)
    assert (then.pot, then.to_call, then.opp_stack, then.raise_min, then.raise_max) == (350, 150, 4750, 300, 4900)
    limp = spot("pre-flop", pot=30, owed=10, mine=4990, theirs=4980, wager=10)
    then = Advisor(V)._after_their_bet(limp, 10, 40)
    assert (then.my_wager, then.opp_wager, then.pot, then.to_call, then.raise_min, then.raise_max) == (20, 60, 80, 40, 100, 5000)


def test_checking_to_someone_who_bets_big_earns_more_with_a_strong_hand():
    value = {}
    for size in (0.3, 2.0):
        them = Habits(ActionModel({**STRANGER, FREE: Habit(0.9, 0.85, 1.0, 0.5, size=size)}))
        obs = spot("river", pot=200, big_blind=True)
        value[size] = value_of(Advisor(V, Tuning(ahead=False)).values(obs, EVEN, PLACES, np.full(100, 0.9), them), "check")
    assert value[2.0] > 2 * value[0.3]


# --- the solved strategy as a baseline ------------------------------------------------------------------

def test_the_baseline_is_only_tilted():
    """Equal values: play the baseline. Better by `firmness` times the pot: 2.7 times as often. What the
    baseline never does is never done, however good it looks."""
    advisor, rng, baseline = Advisor(V), random.Random(2), [(CHECK, 0.75), (raise_to(100), 0.25)]
    share = lambda found: sum(advisor.tilt(baseline, found, 200, rng, 0.2) == CHECK for _ in range(5000)) / 5000
    assert share([(CHECK, 10.0), (raise_to(100), 10.0), (raise_to(400), 900.0)]) == pytest.approx(0.75, abs=0.03)
    better = share([(CHECK, 10.0), (raise_to(100), 10.0 + 0.2 * 200)])
    assert better == pytest.approx(0.75 / (0.75 + 0.25 * np.e), abs=0.03)


@pytest.mark.parametrize("belief", [0.0, 1.0])
def test_balanced_play_only_against_balanced_opponents(belief, monkeypatch):
    """As often as we think they are balanced, we play the solved mix. Never against someone who is not."""
    from bots.core import Core
    from toolkit.clock import Budget, Level

    class Firm(SneakPeek):
        firmness = 0.2
    bot, used = Core(Firm(LIMITS), seed=1, now=lambda: 0.0), []
    monkeypatch.setattr(bot.tracker, "belief", lambda name: belief)
    usual = bot.advisor.tilt
    monkeypatch.setattr(bot.advisor, "tilt", lambda *args: used.append(1) or usual(*args))
    for hand in range(1, 31):
        obs = replace(spot("pre-flop", pot=30, owed=10, mine=4990, theirs=4980, wager=10), hand_num=hand)
        bot.on_hand_start(obs, Budget(Level.FULL, 0.01, 0.05, lambda: 0.0))
        action = bot.decide(obs, Budget(Level.FULL, 0.01, 0.05, lambda: 0.0))
        assert action.kind in obs.kinds
    assert len(used) == (30 if belief else 0)
