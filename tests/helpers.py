"""Shared test tools. The organisers' code is the judge wherever possible."""
import importlib
import pathlib
import sys

import pytest

from arena.games import GAMES, REFERENCE
from arena.official import engine_config, load_engine
from tests.finals_variant import FinalsRules
from tools.bundle import bundle
from toolkit.config import LIMITS
from variants.anaconda import Anaconda
from variants.sneak_peek import SneakPeek

STAGE_VARIANT = {"prelims": SneakPeek, "finals": FinalsRules, "anaconda": Anaconda}
STAGE_VARIANT_PATH = {name: game.variant for name, game in GAMES.items()}

if not REFERENCE.exists():
    pytest.exit("Run tools/fetch_reference.sh first: the tests need the organisers' engines.", 2)


class Stage:
    """One stage's engine and `pkbot` package, loaded side by side with the other's."""

    def __init__(self, name):
        self.name = name
        self.engine = load_engine(name, engine_config(name))
        folder = str(GAMES[name].folder / "bots")
        sys.path.insert(0, folder)
        try:
            for key in [k for k in sys.modules if k.split(".")[0] == "pkbot"]:
                del sys.modules[key]
            self.actions = importlib.import_module("pkbot.actions")
            self.states = importlib.import_module("pkbot.states")
            self.runner = importlib.import_module("pkbot.runner")
        finally:
            sys.path.remove(folder)
        self.variant = STAGE_VARIANT[name](LIMITS)

    def info(self, bank=20.0, hand=1, bankroll=0):
        return self.states.GameInfo(bankroll, bank, hand)

    def judge(self, engine_state, move):
        """Send a move the way the organisers' runner does and let their engine rule on it.

        Returns (action the engine applied, complaints it logged).
        """
        wire = _Wire()
        self.runner.Runner(None, wire).send(move)
        wire.reply, wire.text = wire.text, ""
        bot = self.engine.BotProcess("X", "x")
        bot.socketfile = bot.client_socket = wire
        log = []
        applied = bot.query(engine_state, ["T0."], log, 1)
        return applied, log

    def new_hand(self):
        e = self.engine
        deck = e.eval7.Deck()
        deck.shuffle()
        blinds, chips = [10, 20], [4990, 4980]
        if self.name == "prelims":
            hands = [deck.deal(2), deck.deal(2)]
            return e.GameState(0, 0, False, [None, None], blinds, chips, hands, [[], []], deck, None)
        return e.GameState(0, 0, [None, None], blinds, chips, [deck.deal(7), deck.deal(7)], None)

    def view(self, s):
        """The PokerState a bot would hold for the player to act in engine state `s`."""
        seat, st = s.dealer % 2, self.states
        hands = [[], []]
        hands[seat] = [str(c) for c in s.hands[seat]]
        if self.name == "prelims":
            shown = [[], []]
            shown[seat] = [str(c) for c in s.opp_hands[seat]]
            board = [str(c) for c in s.deck.peek(s.street)] if s.street else []
            mine = st.GameState(s.dealer, s.street, s.auction, [None, None], s.wagers, s.chips,
                                hands, shown, board, None)
        else:
            mine = st.GameState(s.dealer, s.street, s.wagers, s.chips, hands, None)
        return st.PokerState(mine, seat)


class _Wire:
    """Fake socket: `text` is what was written to it, `reply` is what it answers."""

    def __init__(self):
        self.text = self.reply = ""

    def write(self, text):
        self.text = text

    def readline(self):
        return self.reply

    def flush(self):
        pass

    def settimeout(self, _):
        pass


def build(tmp_path, stage, strategy):
    path = pathlib.Path(tmp_path) / f"{stage}_{strategy.split(':')[1]}.py"
    path.write_text(bundle(STAGE_VARIANT_PATH[stage], strategy))
    return path
