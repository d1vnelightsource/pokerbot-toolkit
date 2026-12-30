"""The low gear for very slow machines: plain play that is always legal and never silly."""
import random
from dataclasses import replace

import numpy as np
import pytest

from arena import fast
from arena.roster import file_for
from bots.core import Core
from tests.test_legalise import _random_move
from tests.test_strategy import spot
from toolkit.actions import CALL, CHECK, FOLD, Action
from toolkit.clock import Budget, Level
from toolkit.config import LIMITS
from toolkit.simple import rule_of_thumb
from variants.sneak_peek import SneakPeek

V = SneakPeek(LIMITS)
NOW = lambda: 0.0


def usual(obs, place):
    rng = random.Random(1)
    picks = [rule_of_thumb(obs, place, V, rng).kind for _ in range(100)]
    return max(set(picks), key=picks.count)


def test_clear_cases():
    for street in V.rounds[1:]:
        assert usual(spot(street), 0.95) == "raise" and usual(spot(street), 0.5) == "check"
        assert usual(spot(street, pot=300, owed=100), 0.05) == "fold"
        assert usual(spot(street, pot=300, owed=100), 0.6) == "call"
        assert usual(spot(street, pot=300, owed=100), 0.95) == "raise"
        assert usual(spot(street, pot=5100, owed=4900, theirs=0), 0.99) == "call"
    opening = spot("pre-flop", pot=30, owed=10, mine=4990, theirs=4980, wager=10)
    assert [usual(opening, p) for p in (0.02, 0.2, 0.7)] == ["fold", "call", "raise"]


def test_no_raising_wars_without_the_very_best():
    """A strong hand raises once. If they raise back, only the very best raises again."""
    facing = spot("flop", pot=300, owed=100)
    raised_back = spot("flop", pot=900, owed=300, wager=300, mine=4600, theirs=4300)
    assert usual(facing, 0.93) == "raise" and usual(raised_back, 0.93) == "call" and usual(raised_back, 0.99) == "raise"


def test_bigger_bets_need_better_hands():
    """Fold the share of hands that a balanced player folds, or a little more."""
    for owed, pot in ((50, 150), (100, 200), (200, 300)):       # half the pot, the pot, twice the pot
        folds = np.mean([rule_of_thumb(spot("river", pot=pot, owed=owed), p, V, random.Random(1)) == FOLD
                         for p in np.linspace(0, 1, 200)])
        assert owed / pot <= folds <= owed / pot + 0.08


def test_always_legal(prelims):
    """In thousands of random real situations: only allowed actions, and never a free fold."""
    random.seed(4)
    rng, seen = random.Random(5), 0
    for _ in range(800):
        s = prelims.new_hand()
        while type(s).__name__ == "GameState":
            view = prelims.view(s)
            obs = prelims.variant.observe(prelims.info(), view)
            if "bid" not in obs.kinds:
                a = rule_of_thumb(obs, rng.random(), prelims.variant, rng)
                assert a.kind in obs.kinds and (a.kind != "raise" or obs.raise_min <= a.value <= obs.raise_max)
                assert a.kind != "fold" or obs.to_call > 0
                seen += 1
            s = s.apply_action(_random_move(prelims, s, view, rng))
    assert seen > 2000


def budget(level):
    return Budget(level, 0.01, 0.05, NOW)


def test_a_hand_started_simply_stays_simple_and_the_next_one_does_not():
    """The tracker misses part of such a hand, so it must be left out of it completely."""
    bot = Core(V, seed=1, now=NOW)
    learned = bot.opponent.records
    hand = spot("pre-flop", pot=30, owed=10, mine=4990, theirs=4980, wager=10)
    bot.on_hand_start(hand, budget(Level.FULL))
    first = bot.decide(hand, budget(Level.SIMPLE))
    bot.acted(hand, first)
    flop = replace(spot("flop", pot=200, owed=80), board=("2c", "7d", "Jh"))
    bot.acted(flop, bot.decide(flop, budget(Level.FULL)))       # time again, but the hand stays simple
    assert bot._simple and all(r.seen == 0 for r in learned.values())
    bot.on_hand_end(replace(flop, terminal=True), budget(Level.FULL))

    following = replace(hand, hand_num=2, is_bb=True, pot=90, to_call=40, opp_wager=60, my_wager=20,
                        my_stack=4980, opp_stack=4940, raise_min=100)
    bot.on_hand_start(replace(following, opp_wager=10, pot=30, to_call=0), budget(Level.FULL))
    bot.decide(following, budget(Level.FULL))
    assert not bot._simple and sum(r.seen for r in learned.values()) == 1


def test_simple_level_plays_whole_matches_cleanly_and_beats_weak_bots():
    core = file_for("prelims", "bots.core:Core")
    for opponent in ("caller", "maniac", "random"):
        match = fast.play_match("prelims", f"{core}@SIMPLE", file_for("prelims", opponent), "simple", hands=1000)
        us = match["bots"][0]
        assert us["problems"] == us["errors"] == us["repaired"] == us["fallback"] == 0 and us["chips"] > 0


def test_switching_gears_in_mid_match_never_breaks_anything(monkeypatch):
    """A level drawn at random for every single callback, as on a machine with wild load."""
    rng, real = random.Random(6), fast.new_player

    def nervous(entry, seed):
        player = real(entry, seed)
        if str(entry).endswith("@REDUCED"):
            levels, usual = [l for l in type(player.clock.best_level) if l > 0], player.clock.budget

            def drawn(hands_left):
                player.clock.best_level = rng.choice(levels)
                return usual(hands_left)
            player.clock.budget = drawn
        return player
    monkeypatch.setattr(fast, "new_player", nervous)
    core = file_for("prelims", "bots.core:Core")
    for opponent in ("maniac", "regulars", "pot_odds"):
        us = fast.play_match("prelims", f"{core}@REDUCED", file_for("prelims", opponent), "gears", hands=600)["bots"][0]
        assert us["problems"] == us["errors"] == us["repaired"] == us["fallback"] == 0 and us["crash"] is None
