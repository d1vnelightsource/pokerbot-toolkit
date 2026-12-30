"""Checks that need no knowledge of a game. The first thing to run for a new one.

Real situations are collected by letting two random bots play in the organisers' engine, so nothing
here has to be adapted: a new entry in arena/games.py is tested at once.
"""
import random
import time

import pytest

from arena import fast
from arena.games import GAMES
from arena.roster import POOL, file_for
from toolkit.actions import Action
from toolkit.cards import to_mask
from toolkit.knowledge import knowledge_for
from toolkit.odds import odds_for
from tools import practice_game

NAMES = [name for name in GAMES if name != "finals"]        # that one is a stand-in for safety tests
for made in practice_game.GAMES:
    practice_game.make(made)
_seen = {}


def situations(name, monkeypatch):
    """(info, state) of every decision in 250 hands between two random bots, in order, per bot."""
    if name not in _seen:
        found, real = ([], []), fast.new_player

        def spy(entry, seed):
            player, mine = real(entry, seed), found[len(found[0]) > 0 or spy.made]
            spy.made = True
            for call in ("on_hand_start", "get_move", "on_hand_end"):
                usual = getattr(player, call)
                setattr(player, call, lambda info, state, usual=usual, call=call: (mine.append((call, info, state)),
                                                                                  usual(info, state))[1])
            return player
        spy.made = False
        monkeypatch.setattr(fast, "new_player", spy)
        bot = file_for(name, "random")
        fast.play_match(name, bot, bot, "situations", hands=250)
        _seen[name] = found
    return _seen[name]


@pytest.mark.parametrize("name", NAMES)
def test_every_situation_is_understood(name, monkeypatch):
    """Every street and every action class the organisers' client sends must have a name we know."""
    variant = GAMES[name].rules()
    streets, kinds = set(), set()
    for call, info, state in situations(name, monkeypatch)[0]:
        obs = variant.observe(info, state)
        if call == "get_move":
            streets.add(obs.street)
            kinds |= obs.kinds
            assert obs.kinds and (obs.street in variant.rounds) != bool(obs.kinds & set(variant.special_classes))
            assert obs.street not in variant.rounds or obs.pot > 0 and obs.raise_min <= obs.raise_max
            assert len(obs.hand) == variant.hand_size(obs.street) and len(obs.board) <= variant.board_cards
    assert set(variant.rounds) <= streets and variant.first_street == variant.rounds[0]
    assert kinds <= set(variant.classes), f"unknown actions: {kinds - set(variant.classes)}"


@pytest.mark.parametrize("name", NAMES)
def test_special_phases_are_always_played_legally(name, monkeypatch):
    """Our choice and the emergency choice pass our own check, and nonsense is refused or repaired."""
    variant, rng = GAMES[name].rules(), random.Random(1)
    special, tested = variant.special_play(variant), 0
    for call, info, state in situations(name, monkeypatch)[0]:
        if call != "get_move":
            continue
        obs = variant.observe(info, state)
        special.saw(obs)
        for kind in obs.kinds & set(variant.special_classes):
            tested += 1
            for action in (variant.default_special(obs, kind), special.act(obs, kind, rng.random())):
                assert action.kind == kind and variant.fix_special(obs, action) == action
            for junk in (None, "x", -5, 10**9, 3.7, (), (0, 0), [99], float("nan"), object()):
                fixed = variant.fix_special(obs, Action(kind, junk))
                assert fixed is None or variant.fix_special(obs, fixed) == fixed
    assert tested > 50 or not variant.special_classes


@pytest.mark.parametrize("name", NAMES)
def test_knowledge_answers_every_question(name, monkeypatch):
    """Which hands may they hold, how good is each, what is our chance: arrays of the same length with
    sensible numbers, whatever happens."""
    variant = GAMES[name].rules()
    knowledge = knowledge_for(variant, odds_for(variant, seed=1))
    from toolkit.config import FULL_EFFORT, MINIMAL_EFFORT
    ranges, looked = None, 0
    for call, info, state in situations(name, monkeypatch)[1][:1500]:
        obs = variant.observe(info, state)
        if call == "on_hand_start":
            ranges = [knowledge.start(obs)]
        elif call == "get_move":
            again = knowledge.dealt_again(obs)
            ranges = ranges if again is None else [again[0]]
            ranges = knowledge.narrow(ranges, obs)
            effort = FULL_EFFORT if looked % 2 else MINIMAL_EFFORT
            opp = ranges[0]
            wins, places = knowledge.wins(opp, obs, effort), knowledge.places_now(opp.hands, obs, effort)
            assert len(opp) == len(wins) == len(places) > 0 and opp.weights.sum() == pytest.approx(1.0)
            assert not (opp.hands & to_mask(obs.hand)).any()        # they can't hold our cards, also after an exchange
            for x in (wins, places):
                assert 0 <= x.min() and x.max() <= 1
            assert 0 <= knowledge.rough(obs) <= 1 and (obs.street not in variant.rounds or 0 <= knowledge.own_place(obs) <= 1)
            looked += 1
    assert looked > 300


@pytest.mark.parametrize("effort", ["FULL", "REDUCED", "MINIMAL", "SIMPLE"])
@pytest.mark.parametrize("name", NAMES)
def test_main_strategy_makes_no_errors_at_any_effort(name, effort):
    """The wrapper turns errors into legal moves, so without this check a broken strategy only looks weak."""
    core = f"{file_for(name, 'bots.core:Core')}@{effort}"
    hands = 40 if name == "omaha" and effort == "FULL" else 120         # slow, because the clock stands still here
    for opponent in ("random", "maniac"):
        us = fast.play_match(name, core, file_for(name, opponent), "clean", hands=hands)["bots"][0]
        assert us["errors"] == us["fallback"] == us["repaired"] == us["problems"] == us["hard_stops"] == 0


@pytest.mark.parametrize("name", NAMES)
def test_pool_bots_make_no_errors_either(name):
    """A pool bot that crashes only checks and folds. Beating it proves nothing, and nobody notices. And a
    slow one makes every experiment slow: allow 12 s for a match of 1,000 hands."""
    for bot in POOL:
        us = fast.play_match(name, f"{file_for(name, bot)}@MINIMAL", file_for(name, "caller"), "pool", hands=60)["bots"][0]
        assert us["errors"] == us["fallback"] == us["problems"] == us["hard_stops"] == 0, bot
        assert us["seconds"] < 0.012 * 60, bot


@pytest.mark.parametrize("name", NAMES)
def test_bots_are_ready_at_once(name):
    """A bot that computes tables while loading makes every match of every experiment slower, because the
    arena creates two bots per match. Tables belong into files (tools/solve.py)."""
    core = file_for(name, "bots.core:Core")
    fast.use_stage(name)
    fast.new_player(core, "first")
    started = time.process_time()
    fast.new_player(core, "second")
    assert time.process_time() - started < 0.5
