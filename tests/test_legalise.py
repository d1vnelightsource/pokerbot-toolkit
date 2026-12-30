"""Any strategy output becomes an action the organisers' engine accepts."""
import random

import pytest

from tests.chaos import Chaos
from toolkit.actions import CALL, CHECK, FOLD, Action, Obs, raise_to
from toolkit.config import LIMITS
from toolkit.guard import HardTimeout
from toolkit.safe import SafeBot, legalise
from variants.sneak_peek import SneakPeek

V = SneakPeek(LIMITS)


def obs(kinds, my_wager=0, opp_wager=0, low=20, high=5000, stack=4980, street="flop"):
    return Obs(street, ("As", "Kd"), (), (), stack, stack, my_wager, opp_wager, 40,
               opp_wager - my_wager, True, frozenset(kinds.split()), low, high, 1, 1000, 0, 20.0, 0, False)


FREE = obs("check raise")
FACING = obs("fold call raise", 20, 100, 180, 5000)
FACING_BIG = obs("fold call raise", 20, 3000, 5000, 5000)
FACING_ALL_IN = obs("fold call", 20, 5000, 5000, 5000)
BID = obs("bid", street="auction", stack=300)


@pytest.mark.parametrize("o, given, expected, status", [
    (FREE, raise_to(100), raise_to(100), "ok"),
    (FREE, raise_to(5), raise_to(20), "repaired"),            # small bet rounded up to the minimum
    (FREE, raise_to(9999), raise_to(5000), "repaired"),
    (FREE, raise_to(77.9), raise_to(77), "repaired"),         # fractions round down
    (FREE, raise_to(-5), CHECK, "fallback"),
    (FREE, FOLD, CHECK, "fallback"),                          # folding for free is never right
    (FREE, CALL, CHECK, "fallback"),
    (FACING, CALL, CALL, "ok"),
    (FACING, FOLD, FOLD, "ok"),
    (FACING, CHECK, FOLD, "fallback"),
    (FACING, raise_to(170), raise_to(180), "repaired"),       # within one big blind
    (FACING, raise_to(120), CALL, "repaired"),                # too small to raise, enough to call
    (FACING, raise_to(60), FOLD, "fallback"),                 # offered less than the price
    (FACING_BIG, raise_to(3500), CALL, "repaired"),           # must NOT become a 5000 all-in
    (FACING_BIG, raise_to(200), FOLD, "fallback"),            # must NOT become a 3000 call
    (FACING_ALL_IN, raise_to(200), FOLD, "fallback"),         # must NOT call an all-in
    (FACING_ALL_IN, raise_to(5000), CALL, "repaired"),
    (BID, Action("bid", 50), Action("bid", 50), "ok"),
    (BID, Action("bid", 900), Action("bid", 300), "repaired"),
    (BID, Action("bid", -1), Action("bid", 0), "repaired"),
    (BID, Action("bid", None), Action("bid", 0), "fallback"),
    (BID, CHECK, Action("bid", 0), "fallback"),
])
def test_known_cases(o, given, expected, status):
    assert legalise(o, given, V, LIMITS) == (expected, status)


@pytest.mark.parametrize("junk", [
    None, 5, "raise", ("raise", 100), [], Action(None), Action([]), Action("nonsense"), Action("raise"),
    Action("raise", float("nan")), Action("raise", float("inf")), Action("raise", "40"),
    Action("raise", True), Action("raise", 1j), Action("raise", {}), Action("raise", b"9")])
def test_junk_is_check_else_fold(junk):
    assert legalise(FREE, junk, V, LIMITS) == (CHECK, "fallback")
    assert legalise(FACING, junk, V, LIMITS) == (FOLD, "fallback")
    assert legalise(BID, junk, V, LIMITS) == (Action("bid", 0), "fallback")


def test_never_commits_more_than_asked():
    """A repair may exceed the requested wager by at most one big blind."""
    rng = random.Random(1)
    for _ in range(20000):
        mine = rng.randrange(0, 2000)
        cost = rng.choice([0, rng.randrange(1, 2500)])
        high = 5000
        low = min(high, mine + cost + max(cost, 20))
        o = obs("fold call raise" if cost else "check raise", mine, mine + cost, low, high)
        wanted = rng.randrange(-10, 6000)
        got, _ = legalise(o, raise_to(wanted), V, LIMITS)
        committed = {"raise": got.value, "call": o.opp_wager}.get(got.kind, mine)
        assert committed <= max(wanted + LIMITS.big_blind, mine)


def test_fuzz_against_the_organisers_engine(stage):
    """Random hands, random garbage: the engine must never complain or change our move."""

    class Instant(Chaos):
        HANG_RATE = 0.0

    class NoTimer:
        def call(self, fn, args, seconds):
            return fn(*args)

    random.seed(5)
    legal = random.Random(6)
    bot = SafeBot(Instant(stage.variant), stage.variant, stage.actions, LIMITS, now=lambda: 0.0, timer=NoTimer())
    bot.MAX_TRACES = 0      # keep the output short, but keep counting
    checked = 0
    for hand in range(6000):
        s = stage.new_hand()
        while type(s).__name__ == "GameState":
            view = stage.view(s)
            move = bot.get_move(stage.info(hand=1 + hand % 1000), view)
            applied, complaints = stage.judge(s, move)
            assert complaints == [], (view.__dict__, move)
            assert type(applied).__name__ == type(move).__name__ and tuple(applied) == tuple(move)
            checked += 1
            # Continue with a random legal move, not ours, to reach deep and odd states.
            s = s.apply_action(_random_move(stage, s, view, legal))
    assert checked > 20000
    assert bot.stats["ok"] > 500 and bot.stats["repaired"] > 500 and bot.stats["fallback"] > 500
    assert bot.stats["wrapper_errors"] == 0


def _random_move(stage, s, view, rng):
    names = {c.__name__: c for c in stage.engine.DECODE_ACTION.values()}
    kind = rng.choice(sorted(c.__name__ for c in view.legal_actions if c.__name__ != "ActionFold"))
    if kind == "ActionRaise":
        low, high = view.raise_bounds
        return names[kind](high if rng.random() < 0.1 else rng.randint(low, min(high, low + view.pot)))
    if kind == "ActionBid":
        return names[kind](rng.randint(0, view.my_chips))
    if kind == "ActionPass":
        return names[kind](rng.sample(range(7), s.pass_count))
    return names[kind]()


def test_wrapper_survives_a_broken_state(stage):
    """If even reading the state fails, still answer with check-else-fold."""

    class Broken:
        street = "TriplePass"

        def __init__(self, *names):
            self.legal_actions = {getattr(stage.actions, n) for n in names}

    bot = SafeBot(Chaos(stage.variant), stage.variant, stage.actions, LIMITS)
    info = stage.info()
    assert type(bot.get_move(info, Broken("ActionCheck", "ActionRaise"))).__name__ == "ActionCheck"
    assert type(bot.get_move(info, Broken("ActionFold", "ActionCall"))).__name__ == "ActionFold"
    special = {"prelims": "ActionBid", "finals": "ActionPass"}[stage.name]
    assert type(bot.get_move(info, Broken(special))).__name__ == special
    assert type(bot.get_move(None, None)).__name__ == "ActionFold"
    assert bot.stats["wrapper_errors"] >= 4


def test_hard_timeout_is_not_an_ordinary_exception():
    assert not issubclass(HardTimeout, Exception)
