"""The file we would upload: up to date, self-contained and playing by the rules."""
import ast
import math
import sys

import pytest

from arena import ledger
from arena.games import GAMES
from arena.official import failures, run_match
from arena.roster import POOL, past_versions
from tests.helpers import build
from tools.bundle import bundle
from tools.certify import certify
from tools.gate import sha

UPLOADS = {name: game.upload for name, game in GAMES.items() if game.upload.exists()}
SAFE_IMPORTS = {"base64", "zlib", "functools", "io", "itertools", "collections", "dataclasses", "enum", "json", "math", "random", "signal",
                "sys", "threading", "time", "traceback", "numpy", "eval7", "pkbot"}


@pytest.mark.parametrize("game", UPLOADS)
def test_submission_is_the_last_accepted_version(game):
    """Only the gate may change what we upload."""
    latest = list(past_versions(game).values())[-1]
    assert UPLOADS[game].read_text() == latest.read_text()
    accepted = [e for e in ledger.entries() if e["stage"] == game and e["event"] in ("founded", "accepted", "refreshed")][-1]
    assert sha(UPLOADS[game]) == accepted.get("after", accepted.get("candidate"))


@pytest.mark.parametrize("name", [*POOL])
def test_every_pool_bot_can_be_built(name):
    bundle("variants.sneak_peek:SneakPeek", POOL[name])


@pytest.mark.parametrize("variant", ["variants.template:MyGame", "variants.sneak_peek:SneakPeek"])
def test_the_safe_first_upload_needs_nothing_but_python(variant):
    """It must run even if the organisers don't allow numpy, or have forgotten to install it."""
    tree = ast.parse(bundle(variant, "bots.check_call:CheckCall"))
    found = {(n.module if isinstance(n, ast.ImportFrom) else a.name).split(".")[0]
             for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    assert found <= {*sys.stdlib_module_names, "pkbot"}, found


@pytest.mark.parametrize("source", [*UPLOADS, "bots.core:Core", "bots.pot_odds:PotOdds"])
def test_no_network_files_or_processes(source):
    """Only harmless imports, and no way round them. For the very files we upload, too."""
    text = UPLOADS[source].read_text() if source in UPLOADS else bundle("variants.sneak_peek:SneakPeek", source)
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert {a.name.split(".")[0] for a in node.names} <= SAFE_IMPORTS
        elif isinstance(node, ast.ImportFrom):
            assert node.module.split(".")[0] in SAFE_IMPORTS
        elif isinstance(node, ast.Name):
            assert node.id not in {"open", "exec", "eval", "compile", "__import__"}
        elif isinstance(node, ast.Attribute):
            # Fields that hold engine internals. And of `io` and numpy, only
            # what works in memory: our tables are stored inside the file.
            assert node.attr not in {"parent_state", "bids", "socketfile", "pokerbot", "FileIO", "open", "memmap", "fromfile",
                                     "tofile", "save", "savetxt", "loadtxt", "genfromtxt", "system", "popen"}
            if isinstance(node.value, ast.Name) and node.value.id == "io":
                assert node.attr == "BytesIO"


@pytest.mark.parametrize("stage_name", ["prelims", "finals", "anaconda"])
def test_broken_strategy_plays_clean_matches(tmp_path, stage_name):
    chaos = build(tmp_path, stage_name, "tests.chaos:Chaos")
    rand = build(tmp_path, stage_name, "bots.random_legal:RandomLegal")
    out = certify(stage_name, chaos, rand, matches=4, workers=4, seed="test")
    assert out["failures"] == {}
    assert out["distinct_matches"] == 4         # different seeds must give different matches
    assert out["reports_found"] == 4 and out["errors"] > 100 and out["hard_stops"] > 0
    assert out["longest_match_s"] < 12.0 and out["slowest_decision_s"] < 1.0


@pytest.mark.parametrize("stage_name", ["prelims", "finals", "anaconda"])
def test_odds_engine_in_full_matches(tmp_path, stage_name):
    """The first bot that thinks: no failures, no errors hidden by the wrapper, on time."""
    odds = build(tmp_path, stage_name, "bots.pot_odds:PotOdds")
    rand = build(tmp_path, stage_name, "bots.random_legal:RandomLegal")
    out = certify(stage_name, odds, rand, matches=2, workers=2, seed="odds")
    assert out["failures"] == {} and out["errors"] == 0 and out["fallback"] == 0
    assert out["hard_stops"] <= 2 and out["longest_match_s"] < 12.0


@pytest.mark.parametrize("stage_name", ["prelims", "finals", "anaconda"])
def test_always_hanging_strategy_never_runs_out_of_time(tmp_path, stage_name):
    hang = build(tmp_path, stage_name, "tests.chaos:AlwaysHang")
    rand = build(tmp_path, stage_name, "bots.random_legal:RandomLegal")
    out = certify(stage_name, hang, rand, matches=2, workers=2, seed="hang")
    assert out["failures"] == {} and out["longest_match_s"] < 12.0


UNSAFE = '''
import random, sys, time
from pkbot.actions import *
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot
class Bot(BaseBot):
    def on_hand_start(self, g, s): pass
    def on_hand_end(self, g, s): pass
    def get_move(self, g, s):
        if g.round_num == 5: {fault}
        if s.can_act(ActionCheck): return ActionCheck()
        if s.can_act(ActionCall): return ActionCall()
        return ActionBid(0)
run_bot(Bot(), parse_args())
'''


@pytest.mark.parametrize("fault, expected", [
    ("return ActionRaise(1)", "invalid"),
    ("return ActionRaise(50.5)", "invalid"),
    ("raise ValueError", "exit_code"),
    ("time.sleep(2.2)", "over_decision_limit"),
    ("time.sleep(4)", "timeout"),
])
def test_the_certifier_catches_unsafe_bots(tmp_path, fault, expected):
    """Control: without our wrapper, each fault must be reported."""
    bad = tmp_path / "bad.py"
    bad.write_text(UNSAFE.format(fault=fault))
    rand = build(tmp_path, "prelims", "bots.random_legal:RandomLegal")
    result = run_match("prelims", bad, rand, seed="control", hands=20, clock=3.0)
    assert expected in failures(result, 0)


def test_repeated_matches_are_not_counted_as_evidence(tmp_path):
    """Two bots that never vary produce one distinct match, however many are played."""
    caller = build(tmp_path, "prelims", "bots.check_call:CheckCall")
    out = certify("prelims", caller, caller, matches=4, workers=4, seed="r", hands=20)
    assert out["matches"] == 4 and out["distinct_matches"] == 1
    assert out["failure_rate_95"][1] > 0.7


def test_same_seed_replays_the_same_match(tmp_path):
    rand = build(tmp_path, "prelims", "bots.random_legal:RandomLegal")
    logs = []
    for name in ("one", "two"):
        folder = tmp_path / name
        run_match("prelims", rand, rand, seed="s", hands=30, keep_logs=folder, repeatable=True)
        logs.append(next(folder.glob("*.glog")).read_text().split("\n", 1)[1])
    assert logs[0] == logs[1]


def test_real_matches_are_not_predictable(tmp_path):
    """Outside the arena every bot draws a secret seed, so nobody can work out our bluffs."""
    rand = build(tmp_path, "prelims", "bots.random_legal:RandomLegal")
    games = [run_match("prelims", rand, rand, seed="s", hands=30)["actions_id"] for _ in range(2)]
    assert games[0] != games[1]


def test_wilson_interval():
    from arena.stats import wilson
    low, high = wilson(0, 1000)
    assert low == 0.0 and math.isclose(high, 0.00383, abs_tol=1e-4)
    low, high = wilson(531, 1000)
    assert 0.5 < low < 0.531 < high
