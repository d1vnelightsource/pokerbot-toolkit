"""Play one match in the organisers' own engine, over real sockets.

The engine file is loaded untouched. Around it we only:
  * choose the two bots and the log folder (normally done in its config.py),
  * reseed Python's random generator at the start of every hand, so deals repeat,
  * set the clock to the written 20 s limit (the prelims file says 30 s),
  * collect timings and look for anything that went wrong.

`run_match` runs this in a separate process and returns a dictionary.
"""
import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import random
import re
import subprocess
import sys
import tempfile
import types

from arena.games import GAMES, REFERENCE, ROOT
from toolkit.config import LIMITS

STAGES = tuple(GAMES)

# Every phrase either engine uses when it rejects or loses a bot's answer.
PROBLEMS = {
    "invalid": re.compile(r"attempted illegal|illegal raise|illegal pass|misformatted"),
    "timeout": re.compile(r"ran out of time"),
    "crash": re.compile(r"disconnected"),
}


def load_engine(stage, config):
    """Import an engine with our config module in place of its own."""
    saved = sys.modules.get("config")
    sys.modules["config"] = config
    try:
        spec = importlib.util.spec_from_file_location(f"{stage}_engine", GAMES[stage].folder / "engine.py")
        engine = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(engine)
        return engine
    finally:
        if saved is None:
            del sys.modules["config"]
        else:
            sys.modules["config"] = saved


def engine_config(stage, file_a="", file_b="", log_dir=""):
    cfg = types.ModuleType("config")
    cfg.PYTHON_CMD = sys.executable
    cfg.GAME_LOG_FOLDER = str(log_dir)
    cfg.BOT_1_NAME, cfg.BOT_2_NAME = "BOT_A", "BOT_B"
    cfg.BOT_1_FILE = cfg.BOT_1_FILE_NAME = str(file_a)
    cfg.BOT_2_FILE = cfg.BOT_2_FILE_NAME = str(file_b)
    cfg.BOTS_FOLDER = str(GAMES[stage].folder / "bots")
    return cfg


REPEATABLE = """import sys
sys.path.insert(0, {root!r})
from arena.fast import new_player
from pkbot.runner import parse_args, run_bot
run_bot(new_player({path!r}, {seed!r}), parse_args())
"""


def _repeatable(path, folder, name, seed):
    """A start-up file that runs a bot with a fixed seed and a stopped clock, as arena/fast.py does."""
    launcher = pathlib.Path(folder) / f"{name}.py"
    launcher.write_text(REPEATABLE.format(root=str(ROOT), path=str(path), seed=seed))
    return launcher


def _host(args):
    # The prelims engine expects `pkbot` beside the bot; we point to it instead.
    os.environ["PYTHONPATH"] = str(GAMES[args.stage].folder / "bots")
    files = [args.a, args.b]
    if args.repeatable:
        files = [_repeatable(f, args.logs, n, args.seed) for f, n in zip(files, ("start_a", "start_b"))]
    engine = load_engine(args.stage, engine_config(args.stage, *files, args.logs))
    engine.NUM_ROUNDS = args.hands
    engine.GAME_CLOCK = args.clock
    if args.repeatable:
        # Bots choose their effort by the time left, so a busy machine would change the play.
        engine.time = types.SimpleNamespace(perf_counter=lambda: 0.0)

    procs = []

    class Watched(engine.BotProcess):
        def __init__(self, *a):
            super().__init__(*a)
            procs.append(self)

    class Seeded(engine.PokerMatch):
        def play_hand(self, players, round_num):
            random.seed(f"{args.seed}:{round_num}")
            super().play_hand(players, round_num)

    engine.BotProcess = Watched
    match = Seeded(small_log=True)
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        match.run()

    bots = []
    for p in procs:
        plog = (pathlib.Path(args.logs) / f"{p.name}.plog").read_text(errors="replace")
        report = re.search(r"^SAFEBOT (\{.*\})$", plog, re.M)
        mine = [line for line in match.log if line.startswith(p.name + " ")]
        bots.append({
            "chips": p.bankroll,
            "connected": p.socketfile is not None,
            "exit_code": p.proc.returncode if p.proc else None,
            "queries": len(p.query_times),
            "total_s": sum(p.query_times),
            "slowest_s": max(p.query_times, default=0.0),
            **{k: sum(bool(rx.search(line)) for line in mine) for k, rx in PROBLEMS.items()},
            "over_decision_limit": sum(t > LIMITS.decision_s for t in p.query_times),
            "report": json.loads(report.group(1)) if report else None,
        })
    # Cards are left out: two matches with the same actions test the same thing.
    actions = [line for line in match.log if re.fullmatch(r"BOT_[AB] [A-Z]\d*", line)]
    return {
        "stage": args.stage, "seed": args.seed, "hands": args.hands,
        "actions_id": hashlib.sha256("\n".join(actions).encode()).hexdigest()[:16],
        # The finals engine repairs some bad passes with only a printed warning.
        "engine_warnings": printed.getvalue().count("[WARNING]"),
        "bots": bots,
        **({"log": match.log} if args.keep_log else {}),
    }


def failures(result, seat):
    """Names of everything that went wrong for one bot in one match."""
    b = result["bots"][seat]
    found = [k for k in (*PROBLEMS, "over_decision_limit") if b[k]]
    if not b["connected"]:
        found.append("not_connected")
    if b["exit_code"] != 0:
        found.append("exit_code")
    if result["engine_warnings"]:
        found.append("engine_warnings")
    return found


def run_match(stage, file_a, file_b, seed, hands=LIMITS.hands, clock=LIMITS.bank_s, keep_logs=None,
              repeatable=False, keep_log=False):
    with tempfile.TemporaryDirectory() as tmp:
        logs = pathlib.Path(keep_logs or tmp)
        logs.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, "-m", "arena.official", "--stage", stage,
               "--a", str(pathlib.Path(file_a).resolve()), "--b", str(pathlib.Path(file_b).resolve()),
               "--seed", str(seed), "--hands", str(hands), "--clock", str(clock), "--logs", str(logs)]
        cmd += ["--repeatable"] * repeatable + ["--keep-log"] * keep_log
        done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        if done.returncode != 0:
            raise RuntimeError(f"engine failed on seed {seed}:\n{done.stderr[-2000:]}")
        return json.loads(done.stdout.splitlines()[-1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=STAGES, required=True)
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", required=True)
    ap.add_argument("--seed", required=True)
    ap.add_argument("--hands", type=int, default=LIMITS.hands)
    ap.add_argument("--clock", type=float, default=LIMITS.bank_s)
    ap.add_argument("--logs", required=True)
    ap.add_argument("--repeatable", action="store_true")
    ap.add_argument("--keep-log", action="store_true")
    print(json.dumps(_host(ap.parse_args())))


if __name__ == "__main__":
    main()
