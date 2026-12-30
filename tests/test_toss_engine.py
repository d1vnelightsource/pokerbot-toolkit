"""Is our practice game really the game of MIT Pokerbots 2026? Plays the same hands through both engines.

MIT's engine is third-party code, so it is not part of this project. To run this test, get it with
    git clone https://github.com/mitpokerbots/engine-2026 reference/mit-engine-2026
"""
import importlib.util
import random
import sys
import types

import eval7
import pytest

from arena.games import GAMES, REFERENCE
from arena.official import engine_config, load_engine
from tools import practice_game

MIT = REFERENCE.parent / "mit-engine-2026" / "engine.py"
practice_game.make("toss")


class Deck:
    """Only what the engines need after the deal."""

    def __init__(self, cards):
        self.cards = cards

    def peek(self, count):
        return self.cards[:count]


@pytest.fixture(scope="module")
def engines(tmp_path_factory):
    if not MIT.exists():
        pytest.skip("MIT's engine is not here")
    ours = load_engine("toss", engine_config("toss", log_dir=tmp_path_factory.mktemp("logs")))
    # Their settings come from a config module and their evaluator from a package of their own. Give them
    # our blinds and stacks, and the organisers' evaluator, which knows hands of eight cards too.
    config = types.ModuleType("config")
    vars(config).update(PLAYER_1_NAME="A", PLAYER_2_NAME="B", STARTING_STACK=5000, BIG_BLIND=20, SMALL_BLIND=10)
    saved = {name: sys.modules.get(name) for name in ("config", "pkrbot")}
    sys.modules.update(config=config, pkrbot=types.SimpleNamespace(evaluate=eval7.evaluate))
    try:
        spec = importlib.util.spec_from_file_location("mit_engine", MIT)
        theirs = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(theirs)
    finally:
        for name, module in saved.items():
            sys.modules.pop(name) if module is None else sys.modules.__setitem__(name, module)
    return ours, theirs


def names(classes):
    """Action classes by a common name. MIT also offers to fold when checking is free; our organisers don't."""
    short = {c.__name__.replace("Action", "").replace("Toss", "Discard") for c in classes}
    return short - {"Fold"} if "Check" in short else short


def test_both_engines_play_the_same_hands(engines):
    ours, theirs = engines
    rng, seen = random.Random(1), {"showdown": 0, "fold": 0, "all-in": 0, "split": 0}
    for _ in range(3000):
        cards = list(eval7.Deck().cards)
        rng.shuffle(cards)
        a, b, (f1, f2, turn, river, unused) = cards[:3], cards[3:6], cards[6:11]
        mine = ours.GameState(0, 0, False, [None, None], [10, 20], [4990, 4980], [list(a), list(b)], [[], []],
                              Deck([f1, f2, turn, river]), None)
        # MIT skips one card of the deck between the flop and the turn.
        mit = theirs.RoundState(0, 0, [10, 20], [4990, 4980], [list(a), list(b)], Deck([f1, f2, unused, turn, river]), [], None)
        wild = rng.random() < 0.2
        while isinstance(mine, ours.GameState):
            assert mine.dealer % 2 == mit.button % 2
            assert (list(mine.wagers), list(mine.chips)) == (list(mit.pips), list(mit.stacks))
            assert [set(h) for h in mine.hands] == [set(h) for h in mit.hands]
            assert (mine.board() if mine.street else []) == mit.board
            legal = mine.get_valid_actions()
            assert names(legal) == names(mit.legal_actions())
            kind = rng.choice(sorted(names(legal)))
            if kind == "Raise":
                assert mine.get_raise_limits() == mit.raise_bounds()
                low, high = mine.get_raise_limits()
                amount = high if wild else rng.randint(low, min(high, low + 200))
                seen["all-in"] += amount == 5000
                mine, mit = mine.apply_action(ours.ActionRaise(amount)), mit.proceed(theirs.RaiseAction(amount))
            elif kind == "Discard":
                index = rng.randrange(3)
                mine, mit = mine.apply_action(ours.ActionToss(index)), mit.proceed(theirs.DiscardAction(index))
                # There the other player has to check before the game goes on.
                assert mit.legal_actions() == {theirs.CheckAction}
                mit = mit.proceed(theirs.CheckAction())
            else:
                mine = mine.apply_action(getattr(ours, "Action" + kind)())
                mit = mit.proceed(getattr(theirs, kind + "Action")())
        assert isinstance(mit, theirs.TerminalState) and list(mine.payoffs) == list(mit.deltas)
        seen["split" if mine.payoffs[0] == 0 else "fold" if kind == "Fold" else "showdown"] += 1
    assert min(seen.values()) > 20, seen


def test_the_client_shows_every_player_the_right_cards(monkeypatch):
    """What the bots are told, against what really happened in the engine."""
    from arena import fast
    from arena.roster import file_for
    said, real_state = [], fast.new_player

    def spy(entry, seed):
        player, usual = real_state(entry, seed), None
        usual = player.get_move

        def get_move(info, state):
            said.append((info.round_num, state.is_bb, state.street, tuple(state.my_hand), tuple(state.board)))
            return usual(info, state)
        player.get_move = get_move
        return player
    monkeypatch.setattr(fast, "new_player", spy)
    bot = file_for("toss", "random")
    log = fast.play_match("toss", bot, bot, "client", hands=150, keep_log=True)["log"]
    held, board, checked = {}, [], 0
    after = iter(said)
    number = 0
    for line in log:
        if line.startswith("Round #"):
            number, held, board = int(line.split("#")[1].split(",")[0]), {}, []
        elif line.startswith("BOT_") and ": [" in line:
            held[line[:5]] = line.split("[")[1].rstrip("]").split()
        elif line.startswith(("Flop", "Turn", "River")):
            board = line.split("[")[1].split("]")[0].split()
        elif line.startswith("BOT_") and line[5] == " " and line[6] in "FCKRX" and " " not in line[6:]:
            name, action = line[:5], line[6:]
            round_num, _, street, hand, seen = next(after)
            assert (round_num, list(hand), list(seen)) == (number, held[name], board)
            assert (street == "toss") == (action[0] == "X") and len(seen) == {"pre-flop": 0, "flop": 4, "turn": 5, "river": 6}.get(street, len(seen))
            if action[0] == "X":
                held[name].pop(int(action[1:]))
                checked += 1
    assert checked > 100 and next(after, None) is None
