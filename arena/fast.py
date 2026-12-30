"""Play matches inside one process, with the organisers' engine and client code unchanged.

Only the socket between the two is replaced: each message goes straight from the engine
to the organisers' runner on the bot's side, and the reply straight back. Everything else,
from the deal to the final bankroll, is their code. So a new engine works here as soon as
it is published.

Matches are exactly repeatable. Deals come from (match seed, hand number), bots get a fixed
seed, and both the engine and the bots see a clock that stands still. Bots therefore always
work at full effort and never run out of time; speed is checked with tools/certify.py.
"""
import contextlib
import functools
import hashlib
import importlib
import importlib.util
import io
import random
import re
import sys
import tempfile
import time
import traceback
import types

import numpy as np
from greenlet import greenlet

from arena.luck import luck_of_hand
from arena.games import GAMES
from arena.official import PROBLEMS, engine_config, load_engine
from toolkit.config import LIMITS
from toolkit.guard import HardTimer
from toolkit.odds import showdown_for

NAMES = ("BOT_A", "BOT_B")
_stage = {"name": None, "client": None}


def stopped_clock():
    return 0.0


class PatientTimer(HardTimer):
    """Stops only a strategy that really hangs. A tighter limit would depend on the machine."""

    def call(self, fn, args, seconds):
        return super().call(fn, args, 10.0)


def use_stage(name):
    """Load one stage's engine and `pkbot` package. A process works on one stage at a time.

    Also loads them again if something else has replaced the package since: bots import it by
    name, so a new bot would otherwise be built against another game's client.
    """
    if _stage["name"] != name or sys.modules.get("pkbot.actions") is not _stage["client"]:
        for key in [k for k in sys.modules if k.split(".")[0] == "pkbot"]:
            del sys.modules[key]
        folders = {str(game.folder / "bots") for game in GAMES.values()}
        sys.path[:] = [str(GAMES[name].folder / "bots")] + [p for p in sys.path if p not in folders]
        _load.cache_clear()
        engine = load_engine(name, engine_config(name, log_dir=tempfile.gettempdir()))
        engine.time = types.SimpleNamespace(perf_counter=stopped_clock)
        engine.open = lambda *args, **kwargs: io.StringIO()     # don't write a log file per match
        _stage.update(name=name, engine=engine, runner=importlib.import_module("pkbot.runner"),
                      client=importlib.import_module("pkbot.actions"))
    return _stage["engine"], _stage["runner"]


def load_bot(path):
    """Import a bundled bot: the very file we would submit. Loaded once per version of the file."""
    return _load(str(path), hashlib.sha256(open(path, "rb").read()).hexdigest())


@functools.lru_cache(maxsize=None)
def _load(path, digest):
    name = f"bot_{digest[:16]}"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def bot_seed(match_seed):
    """The number both bots get in a match. It depends on the match, so bots that draw a random
    personality differ from match to match, but keep it when the seats are swapped."""
    return int(hashlib.sha256(str(match_seed).encode()).hexdigest()[:12], 16)


def new_player(entry, match_seed):
    """`entry` is a bot file, optionally with an effort: "bot.py@REDUCED" never works harder
    than that. Useful for quick experiments; final decisions are made at full effort."""
    path, _, level = str(entry).partition("@")
    module = load_bot(path)
    player = module.make_player(bot_seed(match_seed), stopped_clock, PatientTimer())
    if level:
        player.clock.best_level = module.Level[level]
    return player


class _Connection:
    """Both ends of the socket. The bot's runner lives in a greenlet: a function that can
    be paused while it waits for the next message."""

    def __init__(self, runner_module, player):
        self.message = self.reply = ""
        self.crash = None
        self.seconds, self.slowest, self.queries = 0.0, 0.0, 0
        bot_side = types.SimpleNamespace(readline=self._wait, write=self._answer, flush=lambda: None)
        self.bot = greenlet(runner_module.Runner(player, bot_side).run)
        self.bot.switch()       # runs until the bot waits for its first message

    def hang_up(self):
        """End the bot's side. A paused greenlet would keep the bot and its tables in memory for good."""
        if not self.bot.dead:
            self.bot.throw()

    # bot's end
    def _wait(self):
        return self.bot.parent.switch()

    def _answer(self, text):
        self.reply += text

    # engine's end
    def write(self, text):
        self.message += text

    def flush(self):
        pass

    def settimeout(self, _seconds):
        pass

    def close(self):
        pass

    def readline(self):
        message, self.message, self.reply = self.message, "", ""
        if self.bot.dead:
            return ""           # what a closed socket gives
        started = time.perf_counter()
        try:
            self.bot.switch(message)
        except Exception:
            self.crash = traceback.format_exc()
        spent = time.perf_counter() - started
        self.seconds += spent
        self.slowest = max(self.slowest, spent)
        self.queries += 1
        return self.reply


def play_match(stage, file_a, file_b, seed, hands=LIMITS.hands, keep_log=False):
    """One match. `file_a` starts as small blind. Returns a dictionary, see the end."""
    engine, runner = use_stage(stage)
    files = dict(zip(NAMES, (str(file_a), str(file_b))))
    lines, payoffs, luck, bots = {}, [], [], {}
    # Our own random numbers, so that computing the luck changes nothing in the match.
    rng, rules = np.random.default_rng(bot_seed(seed)), GAMES[stage].rules()
    compare = showdown_for(rules)

    class LocalPlayer(engine.BotProcess):
        def run(self):
            bots[self.name] = new_player(files[self.name], seed)
            lines[self.name] = self.socketfile = self.client_socket = _Connection(runner, bots[self.name])

        def stop(self):
            pass

        def query(self, state, *rest):
            self.state = state
            return super().query(state, *rest)

    class RepeatableMatch(engine.PokerMatch):
        def play_hand(self, players, round_num):
            random.seed(f"{seed}:{round_num}")
            before = {p.name: p.bankroll for p in players}
            super().play_hand(players, round_num)
            payoffs.append(next(p.bankroll - before[p.name] for p in players if p.name == NAMES[0]))
            dealt = luck_of_hand(players[0].state, engine.STARTING_STACK, rng, rules.board_cards, compare)  # for seat 0
            luck.append(dealt if players[0].name == NAMES[0] else -dealt)

    saved = engine.BotProcess, engine.NUM_ROUNDS, engine.GAME_CLOCK
    engine.BotProcess, engine.NUM_ROUNDS, engine.GAME_CLOCK = LocalPlayer, hands, LIMITS.bank_s
    engine.BOT_1_NAME, engine.BOT_2_NAME = NAMES
    try:
        match = RepeatableMatch(small_log=True)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            match.run()
    finally:
        engine.BotProcess, engine.NUM_ROUNDS, engine.GAME_CLOCK = saved
        for line in lines.values():
            line.hang_up()

    chips = sum(payoffs)
    actions = [line for line in match.log if re.fullmatch(r"BOT_[AB] [A-Z]\d*", line)]
    sides = []
    for i, name in enumerate(NAMES):
        mine = [line for line in match.log if line.startswith(name + " ")]
        stats = bots[name].stats
        sides.append({
            "chips": chips if i == 0 else -chips,
            "seconds": lines[name].seconds, "slowest": lines[name].slowest, "queries": lines[name].queries,
            # As the engine saw it. A crashed bot shows up here too, because it stops answering.
            "problems": sum(bool(rx.search(line)) for rx in PROBLEMS.values() for line in mine)
                        + printed.getvalue().count("[WARNING]"),
            "crash": lines[name].crash,
            **{k: stats[k] for k in ("decisions", "repaired", "fallback", "errors", "hard_stops")},
        })
    result = {"stage": stage, "seed": seed, "hands": hands, "payoffs": payoffs, "luck": luck, "bots": sides,
              "actions_id": hashlib.sha256("\n".join(actions).encode()).hexdigest()[:16]}
    if keep_log:
        result["log"] = match.log
    return result
