"""The clock can't be drained, and nothing can hang."""
import random
import sys
import time
from collections import Counter
from dataclasses import replace

import pytest

from tests.chaos import AlwaysHang
from toolkit.actions import CHECK, FOLD, raise_to
from toolkit.clock import Budget, Level, MatchClock
from toolkit.config import LIMITS
from toolkit.guard import HardTimeout, HardTimer
from toolkit.safe import SafeBot
from toolkit.strategy import Strategy


class FakeTime:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


@pytest.mark.parametrize("bank", [30.0, 20.0, 5.0])
def test_total_time_is_bounded_even_if_every_call_hangs(bank):
    clock = MatchClock(LIMITS, FakeTime())
    clock.sync(bank)
    for hand in range(LIMITS.hands):
        for _ in range(10):
            b = clock.budget(LIMITS.hands - hand)
            assert b.hard_s <= LIMITS.decision_s / 4
            clock.charge(b.hard_s)
    assert clock.used < min(bank, LIMITS.bank_s)


@pytest.mark.parametrize("bank", [0.2, 1.0, 20.0])
def test_repeated_hangs_on_the_last_hand_stay_inside_the_bank(bank):
    """With one hand left the allowance per call is at its largest."""
    clock = MatchClock(LIMITS, FakeTime())
    clock.sync(bank)
    for _ in range(500):
        clock.charge(clock.budget(1).hard_s)
    assert clock.used < 0.95 * bank


def test_using_every_soft_allowance_stays_on_target():
    clock = MatchClock(LIMITS, FakeTime())
    clock.sync(20.0)
    for hand in range(LIMITS.hands):
        for _ in range(8):
            clock.charge(clock.budget(LIMITS.hands - hand).soft_s)
    assert clock.used < LIMITS.target_s + 8 * LIMITS.hands * LIMITS.minimal_soft_s
    assert clock.used < 20.0 - LIMITS.reserve_s


# Time per hand our bots take at each level on the development machine. The pot-odds bot has no
# special way to play at the simple level.
OUR_COST = {Level.FULL: 0.0041, Level.REDUCED: 0.0021, Level.MINIMAL: 0.0013, Level.SIMPLE: 0.0013}
CORE_COST = {Level.FULL: 0.0090, Level.REDUCED: 0.0040, Level.MINIMAL: 0.0033, Level.SIMPLE: 0.0006}


def our_bot(slower=1.0, cost=OUR_COST):
    return lambda budget: slower * cost[budget.level] / 4


def all_it_may(budget):
    return budget.soft_s


class Played:
    """A simulated match in which the engine bills `outside(hand)` seconds on top of our own time.

    billed, half: seconds billed in total and by half-time
    levels: share of decisions at each level, for each half
    real: hands' worth of decisions made by the strategy
    out_at: the hand in which time ran out, or None
    """

    def __init__(self, outside=lambda hand: 0.0005, thinks=all_it_may, decisions=4, limits=LIMITS):
        clock = MatchClock(limits, FakeTime())
        self.billed = self.half = self.real = 0.0
        self.levels, self.out_at = [Counter(), Counter()], None
        for hand in range(limits.hands):
            if hand == limits.hands // 2:
                self.half = self.billed
            for _ in range(decisions):
                if self.billed >= limits.bank_s:        # the engine stops asking
                    self.out_at = self.out_at or hand
                    continue
                clock.sync(limits.bank_s - self.billed)
                b = clock.budget(limits.hands - hand)
                self.levels[2 * hand // limits.hands][b.level] += 2 / (limits.hands * decisions)
                own = 0.0 if b.level == Level.FALLBACK else thinks(b)
                self.real += (b.level != Level.FALLBACK) / decisions
                clock.charge(own)
                self.billed += own + outside(hand) / decisions


@pytest.mark.parametrize("thinks", [all_it_may, our_bot(4), our_bot(3)])
def test_time_is_spent_evenly(thinks):
    """A strategy that wants more than its share is slowed down from the start, not at the end."""
    m = Played(thinks=thinks)
    assert LIMITS.target_s - 0.5 < m.billed < LIMITS.promise_s
    assert 0.48 < m.half / m.billed < 0.53
    assert abs(m.levels[0][Level.FULL] - m.levels[1][Level.FULL]) < 0.05
    assert m.levels[0][Level.MINIMAL] < 0.12 and m.levels[1][Level.MINIMAL] < 0.12


@pytest.mark.parametrize("ms", [0, 1, 3, 6, 8])
@pytest.mark.parametrize("thinks", [all_it_may, our_bot(1), our_bot(3)])
def test_target_is_met_with_delays_outside_our_control(ms, thinks):
    """Up to 8 s of unavoidable delay, the match still ends close to the 12 s target."""
    m = Played(lambda hand: ms / 1000, thinks)
    assert m.billed < 12.5 and m.real == pytest.approx(LIMITS.hands)


CROWDS = {
    "15 ms a hand": lambda hand: 0.015,
    "arrives halfway": lambda hand: 0.0005 if hand < 500 else 0.020,
    "arrives late": lambda hand: 0.0005 if hand < 800 else 0.040,
    "leaves": lambda hand: 0.020 if hand < 400 else 0.001,
    "short stalls": lambda hand: 0.3 if hand % 40 == 0 else 0.001,
    "long stalls": lambda hand: 2.0 if hand % 200 == 150 else 0.001,
}


@pytest.mark.parametrize("thinks", [all_it_may, our_bot(1), our_bot(4)])
@pytest.mark.parametrize("crowd", CROWDS)
def test_crowded_machine_neither_runs_out_nor_scares_us(crowd, thinks):
    m = Played(CROWDS[crowd], thinks)
    assert m.out_at is None and m.billed < LIMITS.bank_s - 0.2
    assert m.real > 0.85 * LIMITS.hands


@pytest.mark.parametrize("ms", [20, 30])
def test_hopeless_machine_we_still_play_as_long_as_possible(ms):
    """The delays alone use up the bank. Play nearly as many hands as anyone could."""
    m = Played(lambda hand: ms / 1000, our_bot())
    most = LIMITS.bank_s / (ms / 1000 + OUR_COST[Level.MINIMAL])
    assert m.real > 0.85 * most


def test_can_be_told_to_finish_at_any_price():
    """If a timeout loses the match, fold early on a very slow machine rather than run out."""
    strict = replace(LIMITS, timeout_loses_match=True)
    for thinks in (all_it_may, our_bot(1), our_bot(4)):
        m = Played(lambda hand: 0.0175, thinks, limits=strict)
        assert m.out_at is None and m.billed < LIMITS.bank_s - 1.0


@pytest.mark.parametrize("slower, ends_by, most_simple", [(1, 12.3, 0.01), (2, 12.3, 0.01), (4, 17.2, 0.05), (7, 17.2, 0.6),
                                                         (12, 17.2, 0.9)])
@pytest.mark.parametrize("ms", [0.5, 4])
def test_main_strategy_plays_every_hand_even_on_a_very_slow_machine(slower, ends_by, most_simple, ms):
    """Sixteen matches at once on four cores made our main strategy seven times slower. Before it had
    a simple level, it used 19.5 of the 20 seconds and folded much of the match."""
    m = Played(lambda hand: ms / 1000, our_bot(slower, CORE_COST))
    assert m.out_at is None and m.real == pytest.approx(LIMITS.hands) and m.billed < ends_by
    simple = (m.levels[0][Level.SIMPLE] + m.levels[1][Level.SIMPLE]) / 2
    assert simple < most_simple                                 # the low gear only as much as it must


def test_a_smaller_bank_than_announced_is_respected():
    """The engine grants only 10 s and the machine is seven times slower than ours."""
    clock, billed, thinks = MatchClock(LIMITS, FakeTime()), 0.0, our_bot(7, CORE_COST)
    for hand in range(LIMITS.hands):
        for _ in range(4):
            clock.sync(10.0 - billed)
            b = clock.budget(LIMITS.hands - hand)
            assert b.level > Level.FALLBACK
            clock.charge(thinks(b))
            billed += thinks(b) + 0.0005 / 4
    assert billed < 8.8


def test_the_simple_level_comes_last_and_passes():
    """First minimal effort, breaking the target. Rules of thumb only when the later limit is at risk."""
    clock = MatchClock(LIMITS, FakeTime())
    clock.sync(20.0)
    clock.budget(1000)
    saved = LIMITS.saved_hands / LIMITS.hands
    clock.charge(1.1 * saved * LIMITS.target_s)
    assert clock.budget(1000).level == Level.MINIMAL
    clock.charge(saved * (LIMITS.slow_fraction * LIMITS.bank_s - LIMITS.target_s))
    assert clock.budget(1000).level == Level.SIMPLE
    assert [clock.budget(1000 - hand).level for hand in range(1, 9)][-1] >= Level.REDUCED      # paid back


def test_a_single_stall_is_not_mistaken_for_a_crowd():
    """Neither in mid-match nor at the very start."""
    for bad in (0, 300):
        m = Played(lambda hand: 0.3 if hand == bad else 0.0005, our_bot())
        assert m.real == pytest.approx(LIMITS.hands)
        assert m.levels[0][Level.FULL] > 0.9 and m.levels[1][Level.FULL] > 0.99


def test_uneven_delays_do_not_make_us_nervous():
    """Delays that average 5 ms a hand but vary a lot leave room for full effort throughout."""
    rng = random.Random(1)
    delays = [rng.expovariate(1 / 0.005) for _ in range(LIMITS.hands)]
    m = Played(lambda hand: delays[hand], our_bot())
    assert m.levels[0][Level.FULL] > 0.98 and m.levels[1][Level.FULL] > 0.98
    assert m.billed < 12.5


def test_one_expensive_hand_is_paid_back_quickly():
    """Using far more than the allowance lowers the level, and a few hands later it is back."""
    clock = MatchClock(LIMITS, FakeTime())
    clock.sync(20.0)
    assert clock.budget(900).level == Level.FULL
    clock.charge(0.5)
    assert Level.FALLBACK < clock.budget(900).level <= Level.MINIMAL
    after = [clock.budget(900 - hand).level for hand in range(1, 11)]
    assert after[0] <= Level.MINIMAL and after[-1] == Level.FULL and after == sorted(after)


def test_levels_get_cheaper_with_a_hungrier_strategy():
    """The more a strategy takes per decision, the less often it runs at full effort."""
    full = []
    for per_hand in (0.004, 0.011, 0.018, 0.030):
        levels = Played(thinks=lambda b: per_hand / 4).levels
        full.append(levels[0][Level.FULL] + levels[1][Level.FULL])
    assert full[0] > 1.99 and full[1] > 1.9 and full == sorted(full, reverse=True)
    assert full[3] < 0.5


def test_fallback_when_the_bank_is_nearly_gone():
    clock = MatchClock(LIMITS, FakeTime())
    clock.sync(20.0)
    clock.charge(17.9)
    assert clock.budget(100).level != Level.FALLBACK
    clock.charge(0.2)
    assert clock.budget(100).level == Level.FALLBACK


def test_engine_time_corrects_ours_upwards_only():
    clock = MatchClock(LIMITS, FakeTime())
    clock.sync(20.0)
    clock.charge(1.0)
    clock.sync(17.0)            # engine says 3 s are gone
    assert clock.used == pytest.approx(3.0)
    clock.sync(19.0)
    assert clock.used == pytest.approx(3.0)
    clock.sync(float("nan"))
    clock.sync(0.0)
    assert clock.used == pytest.approx(3.0)


def test_a_30_second_engine_clock_is_treated_as_20():
    clock = MatchClock(LIMITS, FakeTime())
    clock.sync(30.0)
    assert clock.bank == LIMITS.bank_s and clock.target == LIMITS.target_s


def test_budget_expires():
    now = FakeTime()
    b = Budget(Level.FULL, 0.02, 0.06, now)
    assert not b.expired() and b.left() == pytest.approx(0.02)
    now.t = 0.02
    assert b.expired()


timer_needed = pytest.mark.skipif(not HardTimer().available, reason="no interval timer on this system")


def loop():
    while True:
        pass


def hide_errors():
    while True:
        try:
            time.sleep(0.001)
        except Exception:
            pass


def swallow_first_interrupt():
    try:
        time.sleep(5)
    except BaseException:
        time.sleep(5)


@timer_needed
@pytest.mark.parametrize("fn", [loop, hide_errors, swallow_first_interrupt, lambda: time.sleep(5)])
def test_hard_timer_stops(fn):
    started = time.perf_counter()
    with pytest.raises(HardTimeout):
        HardTimer().call(fn, (), 0.03)
    assert time.perf_counter() - started < 0.5


@timer_needed
def test_timer_never_fires_outside_the_guarded_call():
    """Stops land in `fn` or not at all, even when the time runs out as it returns."""
    timer, stopped = HardTimer(), 0
    for i in range(3000):
        try:
            timer.call(lambda: sum(range(200)), (), 1e-6 * (1 + i % 12))
        except HardTimeout:
            stopped += 1
        sum(range(500))         # a stray alarm would blow up here
    assert stopped > 0


def test_alarm_that_lands_outside_the_function_is_ignored():
    """Deterministic version: deliver the alarm at each possible place by hand."""
    timer = HardTimer()

    def fn():
        here = sys._getframe()
        timer._on_alarm(0, here.f_back)             # inside call() itself, e.g. its clean-up
        timer._on_alarm(0, here.f_back.f_back)      # in the code that used the timer
        with pytest.raises(HardTimeout):
            timer._on_alarm(0, here)                # inside the guarded function
        return "finished"

    assert timer.call(fn, (), 5.0) == "finished"
    timer._on_alarm(0, sys._getframe())             # a late alarm, after the call


def test_works_without_an_os_timer():
    """What happens on Windows: no hard stop, but everything else still works."""
    timer = HardTimer(enabled=False)
    assert not timer.available and timer.call(lambda x: x + 1, (1,), 0.01) == 2


@timer_needed
def test_strategy_is_rested_after_repeated_hangs(prelims):
    limits = replace(LIMITS, hard_floor_s=0.002, hard_multiple=0.1)
    bot = SafeBot(AlwaysHang(prelims.variant), prelims.variant, prelims.actions, limits)
    view = prelims.view(prelims.new_hand())
    for hand in range(1, 40):
        assert type(bot.get_move(prelims.info(hand=hand), view)).__name__ == "ActionFold"
    assert bot.stats["rested"] >= 25 and bot.stats["hard_stops"] <= 14


@timer_needed
def test_strategy_is_told_what_was_really_played(prelims):
    """Repaired, crashed and hung decisions: `acted` gets the final action each time."""
    told = []

    class Trouble(Strategy):
        def acted(self, obs, action):
            told.append(action)

        def decide(self, obs, budget):
            if obs.hand_num == 1:
                return raise_to(99999)
            if obs.hand_num == 2:
                raise ValueError
            loop()

    bot = SafeBot(Trouble(prelims.variant), prelims.variant, prelims.actions, LIMITS)
    view = prelims.view(prelims.new_hand())
    for hand in (1, 2, 3):
        bot.get_move(prelims.info(hand=hand), view)
    assert told == [raise_to(5000), FOLD, FOLD]
    assert bot.stats["hard_stops"] == 1 and bot.stats["errors"] == 1


@timer_needed
def test_hanging_bookkeeping_cannot_drain_the_clock(prelims):
    class SlowNotes(Strategy):
        def acted(self, obs, action):
            loop()

        def decide(self, obs, budget):
            return CHECK

    limits = replace(LIMITS, hands=100, bank_s=0.5, target_s=0.3)
    bot = SafeBot(SlowNotes(prelims.variant), prelims.variant, prelims.actions, limits)
    view = prelims.view(prelims.new_hand())
    started = time.perf_counter()
    for hand in range(1, 101):
        bot.get_move(prelims.info(bank=0.5, hand=hand), view)
    assert time.perf_counter() - started < 0.5
    # The danger was real: at the usual 10 ms each, this many hangs need twice the bank.
    assert bot.stats["hard_stops"] * limits.hard_floor_s >= 1.0


def test_strategy_sees_only_public_fields(stage):
    """The bot must use the documented PokerState fields and nothing behind them."""
    allowed = {"is_terminal", "street", "my_hand", "board", "opp_revealed_cards", "opp_hand", "my_chips",
               "opp_chips", "my_wager", "opp_wager", "pot", "cost_to_call", "is_bb", "legal_actions",
               "payoff", "raise_bounds"}
    touched = set()

    class Spy:
        def __init__(self, real):
            object.__setattr__(self, "_real", real)

        def __getattribute__(self, name):
            real = object.__getattribute__(self, "_real")
            touched.add(name)
            return getattr(real, name)

    class Checks(Strategy):
        def decide(self, obs, budget):
            return CHECK

    bot = SafeBot(Checks(stage.variant), stage.variant, stage.actions, LIMITS)
    view = Spy(stage.view(stage.new_hand()))
    bot.on_hand_start(stage.info(), view)
    bot.get_move(stage.info(), view)
    bot.on_hand_end(stage.info(), view)
    assert touched and touched <= allowed
    assert bot.stats["wrapper_errors"] == 0
