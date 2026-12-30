"""Can the arena be trusted? It must agree with the real engine, repeat itself exactly,
state honest intervals, notice real differences and not invent any."""
import ast
import gc
import json
import os
import pathlib
import subprocess
import sys
import time
import weakref
from concurrent.futures import Future
from dataclasses import replace

import numpy as np
import pytest

from arena import duels, fast, ledger, roster
from arena.duels import flip, play_all, summary
from arena.official import ROOT, run_match
from arena.report import cross_table, matchup_table
from arena.roster import HeldOutError, build, file_for
from arena.stats import FOUR_LOOKS, mean_interval, t_factor, win_interval
from tests.helpers import Stage
from tools.gate import Rules, compare, judge, run_gate, same_play


@pytest.fixture(autouse=True)
def private_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(duels, "CACHE", tmp_path / "cache")


# --- faithful and repeatable -------------------------------------------------------------

@pytest.mark.parametrize("stage", ["prelims", "finals"])
def test_agrees_with_the_real_engine_line_by_line(stage):
    """Same deals, same actions, same chips as the organisers' engine over real sockets."""
    a, b = file_for(stage, "pot_odds"), file_for(stage, "random")
    real = run_match(stage, a, b, "agree", hands=250, repeatable=True, keep_log=True)
    ours = fast.play_match(stage, a, b, "agree", hands=250, keep_log=True)
    assert len(ours["log"]) > 3000
    assert ours["log"][1:] == real["log"][1:]           # the first line is the time of day
    assert [x["chips"] for x in ours["bots"]] == [x["chips"] for x in real["bots"]]


def test_repeatable_matches_do_not_depend_on_machine_speed(monkeypatch):
    """With a time bank that would really run out, the replay must still be exact."""
    monkeypatch.setattr(fast, "LIMITS", replace(fast.LIMITS, bank_s=0.3))
    a, b = file_for("prelims", "pot_odds"), file_for("prelims", "random")
    real = run_match("prelims", a, b, "speed", hands=150, clock=0.3, repeatable=True, keep_log=True)
    ours = fast.play_match("prelims", a, b, "speed", hands=150, keep_log=True)
    assert ours["bots"][0]["seconds"] > 0.3
    assert ours["log"][1:] == real["log"][1:]


def test_another_games_client_in_memory_changes_nothing():
    """Bots import the organisers' client by name. If other code has loaded the finals version in the
    meantime, the arena must notice, or the next bot plays against the wrong game."""
    play = lambda bot: fast.play_match("prelims", file_for("prelims", bot), file_for("prelims", "caller"), "client", hands=60)
    play("maniac")
    Stage("finals")
    after = play("bluff_heavy")                 # a bot this process hasn't loaded yet
    assert after["bots"][0]["repaired"] < after["bots"][0]["decisions"] / 4
    fast.use_stage("finals")
    fast.use_stage("prelims")
    assert play("bluff_heavy")["actions_id"] == after["actions_id"]


def test_same_results_for_any_number_of_workers():
    a, b, c = (file_for("prelims", n) for n in ("adaptive", "maniac", "pot_odds"))
    jobs = [(x, y, f"w{i}") for x, y in ((a, b), (c, a)) for i in range(3)]
    one = play_all("prelims", jobs, workers=1, hands=60, cache=False)
    many = play_all("prelims", jobs[::-1], workers=4, hands=60, cache=False)[::-1]
    for x, y in zip(one, many):
        assert (x["ids"], x["chips"], x["score"], x["seed"]) == (y["ids"], y["chips"], y["score"], y["seed"])


def test_slow_bots_do_not_run_out_of_time_here(monkeypatch):
    """The arena measures play, not speed: its clock stands still even for a tiny time bank."""
    monkeypatch.setattr(fast, "LIMITS", replace(fast.LIMITS, bank_s=0.02))
    match = fast.play_match("prelims", file_for("prelims", "pot_odds"), file_for("prelims", "caller"), "slow",
                            hands=60, keep_log=True)
    assert match["bots"][0]["seconds"] > 0.02
    assert match["bots"][0]["problems"] == 0 and not any("ran out of time" in line for line in match["log"])


def test_seats_are_swapped_and_deals_repeat():
    """In the second match each bot gets the cards the other had in the first."""
    a, b = file_for("prelims", "caller"), file_for("prelims", "template")
    logs = [fast.play_match("prelims", *files, "swap", hands=40, keep_log=True)["log"] for files in ((a, b), (b, a))]
    dealt = [[line for line in log if "[" in line and "shows" not in line and "Flop" not in line
              and "Turn" not in line and "River" not in line and "revealed" not in line] for log in logs]
    assert len(dealt[0]) == 80 and dealt[0] == dealt[1]     # BOT_A is a different bot in each match


def test_both_orders_are_one_result():
    a, b = file_for("prelims", "tight"), file_for("prelims", "maniac")
    several = [(play_all("prelims", [(a, b, s)], hands=60)[0], play_all("prelims", [(b, a, s)], hands=60)[0])
               for s in ("o", "o1", "o2", "o3")]
    assert all(x["score"] == 1 - y["score"] and x["per_hand"] == -y["per_hand"] for x, y in several)
    assert any(x["score"] != 0.5 for x, _ in several)       # or the line above would prove nothing
    ab, ba = several[0]
    assert ab["chips"] == [-c for c in ba["chips"][::-1]] and ab["score"] == 1 - ba["score"]
    assert ab["ids"] == ba["ids"][::-1]
    # Seen from either side, the first match listed is the one that bot started as small blind.
    direct = fast.play_match("prelims", b, a, "o", hands=60)
    assert ba["chips"][0] == direct["bots"][0]["chips"] and ba["ids"][0] == direct["actions_id"]
    assert flip(flip(ab)) == ab and ab["a"]["seconds"] == ba["b"]["seconds"]
    assert play_all("prelims", [(a, b, "o")], hands=60, cache=False)[0]["chips"] == ab["chips"]


def test_cache_never_mixes_up_versions(tmp_path):
    """A changed file is a different bot, even under the same name."""
    a, bot = file_for("prelims", "caller"), tmp_path / "bot.py"
    bot.write_text(file_for("prelims", "tight").read_text())
    first = play_all("prelims", [(bot, a, "c")], hands=40)[0]
    assert len(list(duels.CACHE.rglob("*.json"))) == 1
    assert play_all("prelims", [(bot, a, "c")], hands=40)[0] == first
    bot.write_text(file_for("prelims", "maniac").read_text())
    assert play_all("prelims", [(bot, a, "c")], hands=40)[0]["ids"] != first["ids"]
    assert len(list(duels.CACHE.rglob("*.json"))) == 2


def test_a_bot_rebuilt_during_an_experiment_does_not_get_mixed_in(tmp_path, monkeypatch):
    """This really happened: tests rebuilt a bot while a comparison was running."""
    ours, other = tmp_path / "ours.py", file_for("prelims", "maniac")
    ours.write_text(file_for("prelims", "caller").read_text())
    jobs = [(ours, other, f"mix{i}") for i in range(3)]
    want = [p["ids"] for p in play_all("prelims", jobs, hands=40, cache=False)]

    class Rebuilds:
        """Runs the matches one by one, and replaces the bot's file before the first."""
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def submit(self, fn, *args):
            ours.write_text(file_for("prelims", "random").read_text())
            done = Future()
            done.set_result(fn(*args))
            return done
    monkeypatch.setattr(duels, "_pool", lambda workers: Rebuilds())
    assert [p["ids"] for p in play_all("prelims", jobs, hands=40, cache=False)] == want


def test_finished_matches_leave_memory(monkeypatch):
    """Bots of a big game carry megabytes of tables. Keeping every finished match once filled the memory
    in the middle of an experiment."""
    alive, real = [], fast.new_player

    def watched(entry, seed):
        player = real(entry, seed)
        alive.append(weakref.ref(player))
        return player
    monkeypatch.setattr(fast, "new_player", watched)
    for i in range(3):
        fast.play_match("prelims", file_for("prelims", "caller"), file_for("prelims", "maniac"), f"memory{i}", hands=10)
    gc.collect()
    assert len(alive) == 6 and not any(ref() for ref in alive)


@pytest.mark.skipif(sys.platform == "win32", reason="needs a signal that Windows doesn't have")
def test_workers_stop_with_the_program_they_work_for(tmp_path):
    """The workers of a stopped sweep once kept playing and took half of the machine for ten minutes."""
    script = tmp_path / "long.py"
    script.write_text(f"""import sys, time
sys.path.insert(0, {str(ROOT)!r})
from arena.duels import _pool

def work(_):
    import os
    print(os.getpid(), flush=True)
    time.sleep(60)

if __name__ == "__main__":
    with _pool(2) as pool:
        list(pool.map(work, range(2)))
""")
    main = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, text=True)
    workers = [int(main.stdout.readline()) for _ in range(2)]
    main.kill()
    main.wait()
    for _ in range(80):
        alive = [pid for pid in workers if _exists(pid)]
        if not alive:
            break
        time.sleep(0.1)
    assert not alive


def _exists(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def test_failures_are_counted_not_hidden():
    crasher = build("prelims", "tests.arena_bots:Crasher", "crasher")
    s = summary(play_all("prelims", [(crasher, file_for("prelims", "caller"), "f")], hands=40))
    assert s["errors"] == s["fallback"] == s["decisions"] > 0
    assert s["problems"] == 0 and s["their_problems"] == 0


UNPROTECTED = '''
from pkbot.actions import ActionBid, ActionCall, ActionCheck
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot
class Bot(BaseBot):
    stats = dict.fromkeys(("decisions", "repaired", "fallback", "errors", "hard_stops"), 0)
    def on_hand_start(self, g, s): pass
    def on_hand_end(self, g, s): pass
    def get_move(self, g, s):
        if g.round_num == 5: raise RuntimeError("boom")
        return ActionCheck() if s.can_act(ActionCheck) else ActionCall() if s.can_act(ActionCall) else ActionBid(0)
def make_player(seed=None, now=None, timer=None): return Bot()
if __name__ == "__main__": run_bot(make_player(), parse_args())
'''


def test_a_crashed_bot_is_reported_and_plays_on_as_in_the_real_engine(tmp_path):
    """Without our wrapper an error ends the bot. From then on the engine checks or folds for it."""
    bot, other = tmp_path / "raw.py", file_for("prelims", "random")
    bot.write_text(UNPROTECTED)
    ours = fast.play_match("prelims", bot, other, "crash", hands=60)
    real = run_match("prelims", bot, other, "crash", hands=60, repeatable=True)
    assert "boom" in ours["bots"][0]["crash"] and ours["bots"][0]["problems"] > 0
    assert ours["bots"][1]["problems"] == 0
    assert [x["chips"] for x in ours["bots"]] == [x["chips"] for x in real["bots"]]


def test_fold_detection_matches_the_log(monkeypatch):
    """The adaptive bot's count of our folds must equal the folds in the engine's log."""
    players, real = [], fast.new_player
    monkeypatch.setattr(fast, "new_player", lambda *entry: players.append(real(*entry)) or players[-1])
    for opponent in ("random", "tight"):
        players.clear()
        log = fast.play_match("prelims", file_for("prelims", "adaptive"), file_for("prelims", opponent), "folds",
                              hands=300, keep_log=True)["log"]
        strategy = players[0].strategy
        assert strategy.their_folds == log.count("BOT_B F") > 20
        assert strategy.our_bets == sum(line.startswith("BOT_A R") for line in log) > 20


# --- honest statistics ---------------------------------------------------------------------

def simulated_pairs(rng, p, luck, shape):
    """Pair scores with win probability p. luck < 0: swapping seats reverses who gets lucky."""
    u, v = rng.random(shape), rng.random(shape)
    second = np.where(rng.random(shape) < abs(luck), 1 - u if luck < 0 else u, v)
    return ((u < p) * 1.0 + (second < p)) / 2


def test_t_factor_matches_published_tables():
    for freedom, value in ((5, 2.571), (9, 2.262), (24, 2.064), (49, 2.010), (199, 1.972)):
        assert t_factor(freedom) == pytest.approx(value, abs=0.004)


@pytest.mark.parametrize("p", [0.5, 0.65, 0.9, 0.99])
@pytest.mark.parametrize("n", [10, 50])
def test_win_intervals_hold_95_percent_of_the_time(p, n):
    rng = np.random.default_rng(1)
    for luck in (-0.6, 0.0, 0.4):
        held = 0
        for row in simulated_pairs(rng, p, luck, (3000, n)):
            _, low, high = win_interval(row.tolist())
            held += low <= p <= high
        assert held / 3000 > 0.94


def simulated_duels(rng, edge, count, pairs):
    """Duels between similar bots. `edge` is in units of one pair's spread. Swapping seats cancels
    most of the luck in chips, while who wins each match still depends mostly on the cards."""
    for _ in range(count):
        gain = rng.normal(edge, 1.0, pairs)
        cards = rng.normal(0.0, 3.0, pairs)
        scores = ((gain + cards > 0) * 1.0 + (gain - cards > 0)) / 2
        yield [{"per_hand": g, "score": s} for g, s in zip(gain.tolist(), scores.tolist())]


def verdict_after_looks(pairs, per_look):
    for look in range(per_look, len(pairs) + 1, per_look):
        verdict = judge(pairs[:look], FOUR_LOOKS)
        if verdict != "unclear":
            break
    return verdict


def test_an_equal_bot_rarely_passes_the_gate():
    """Four chances to look, yet at most 1 in 40 bots that are no better gets through."""
    duels_played = simulated_duels(np.random.default_rng(2), 0.0, 4000, 100)
    passed = sum(verdict_after_looks(pairs, 25) == "better" for pairs in duels_played)
    assert passed / 4000 < 0.03


def test_a_better_bot_usually_passes_the_gate():
    duels_played = simulated_duels(np.random.default_rng(3), 0.35, 1000, 100)
    assert sum(verdict_after_looks(pairs, 25) == "better" for pairs in duels_played) / 1000 > 0.85


def test_winning_chips_but_losing_matches_is_not_better():
    """Rare huge wins and frequent small losses: ahead in chips, behind in matches."""
    pairs = [{"per_hand": 40.0 + i % 3, "score": 1.0} for i in range(20)]
    pairs += [{"per_hand": -4.0 - i % 3, "score": 0.0} for i in range(40)]
    assert mean_interval([p["per_hand"] for p in pairs])[1] > 0
    assert judge(pairs, 1.0) != "better"


def test_every_match_meets_a_new_rival_who_stays_the_same_when_seats_are_swapped(monkeypatch):
    met, real = [], fast.new_player
    monkeypatch.setattr(fast, "new_player", lambda *entry: met.append(real(*entry)) or met[-1])
    a, b = file_for("prelims", "caller"), file_for("prelims", "regulars")
    styles = []
    for seed in ("p0", "p1", "p2"):
        met.clear()
        fast.play_match("prelims", a, b, seed, hands=3)
        fast.play_match("prelims", b, a, seed, hands=3)
        assert met[1].strategy.style == met[2].strategy.style
        styles.append(met[1].strategy.style)
    assert len(set(styles)) == 3


def test_same_deals_are_never_counted_twice():
    pair = play_all("prelims", [(file_for("prelims", "caller"), file_for("prelims", "template"), "d")], hands=20)[0]
    with pytest.raises(ValueError):
        summary([pair, pair])


# --- sees what is there, and nothing else ------------------------------------------------------

def test_a_bot_against_itself_is_exactly_even():
    f = file_for("prelims", "adaptive")
    pairs = play_all("prelims", [(f, f, f"s{i}") for i in range(4)], hands=80)
    assert all(p["score"] == 0.5 and sum(p["chips"]) == 0 for p in pairs)


def test_equal_bots_come_out_even():
    """Same player, other random numbers: no difference may be claimed."""
    a, b = file_for("prelims", "maniac"), build("prelims", "tests.arena_bots:OtherManiac", "other_maniac")
    s = summary(play_all("prelims", [(a, b, f"e{i}") for i in range(40)], hands=200))
    assert s["win_rate"][1] < 0.5 < s["win_rate"][2]
    assert s["chips_per_hand"][1] < 0 < s["chips_per_hand"][2]


def test_a_weakened_bot_is_caught():
    a, b = file_for("prelims", "pot_odds"), build("prelims", "tests.arena_bots:Weakened", "weakened")
    s = summary(play_all("prelims", [(f"{a}@REDUCED", f"{b}@REDUCED", f"k{i}") for i in range(12)], hands=1000))
    assert s["chips_per_hand"][1] > 0


# --- the gate --------------------------------------------------------------------------------

def test_held_out_bots_are_out_of_reach():
    for name in roster.HELD_OUT:
        with pytest.raises(HeldOutError):
            file_for("prelims", name)
    for path in ("bots.held_out:Trapper", str(roster.FROZEN / "prelims_trapper.py")):
        with pytest.raises(HeldOutError):
            file_for("prelims", path)


def test_only_the_gate_may_open_the_held_out_bots():
    """No other file imports them or asks for permission to use them."""
    allowed = {"tools/gate.py", "arena/roster.py", "bots/held_out.py", "tests/test_arena.py"}
    for path in ROOT.rglob("*.py"):
        name = path.relative_to(ROOT).as_posix()
        if name.split("/")[0] in ("reference", ".venv", "build") or name in allowed:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            assert not (isinstance(node, ast.ImportFrom) and node.module == "bots.held_out"), name
            assert not (isinstance(node, ast.keyword) and node.arg == "gate"), name


def test_ledger_never_hands_out_the_same_seeds(tmp_path):
    path, seen = tmp_path / "ledger.jsonl", set()
    for expected in (1, 2, 3):          # attempt 2 is abandoned: its seeds stay used
        number = ledger.open_attempt({"name": "x", "stage": "prelims"}, path)
        assert number == expected
        for label in ("current", "trapper"):
            supply = ledger.gate_seeds(number, label)
            fresh = {next(supply) for _ in range(200)}
            assert len(fresh) == 200 and not fresh & seen
            seen |= fresh
        if number != 2:
            ledger.write({"event": "refused", "attempt": number, "stage": "prelims"}, path)
    assert ledger.tries_since_acceptance("prelims", path) == 3
    # Another game has its own count, and an acceptance there changes nothing here.
    assert ledger.tries_since_acceptance("anaconda", path) == 0
    ledger.write({"event": "accepted", "stage": "anaconda"}, path)
    assert ledger.tries_since_acceptance("prelims", path) == 3
    ledger.write({"event": "accepted", "stage": "prelims"}, path)
    assert ledger.tries_since_acceptance("prelims", path) == 0
    assert not any(s.startswith(("tune-", "check-")) for s in seen)


QUICK = Rules(pairs=8, held_out_pairs=8, hands=150, official_matches=2)


def test_gate_accepts_a_clear_improvement(tmp_path):
    path = tmp_path / "ledger.jsonl"
    accepted, why_not = run_gate("prelims", file_for("prelims", "pot_odds"), file_for("prelims", "random"), "test",
                                 "better", QUICK, {"stand_in": file_for("prelims", "caller")}, path, say=lambda *a: None)
    assert accepted and why_not == []
    opened, closed = ledger.entries(path)
    assert (opened["event"], closed["event"], opened["attempt"], closed["attempt"]) == ("opened", "accepted", 1, 1)
    for opponent in ("current", "stand_in"):
        result = closed["results"][opponent]
        assert result["chips_per_hand"][1] > 0 and result["win_rate"][0] >= 0.5


def test_gate_refuses_and_records_a_change_for_the_worse(tmp_path):
    path, said = tmp_path / "ledger.jsonl", []
    accepted, why_not = run_gate("prelims", file_for("prelims", "random"), file_for("prelims", "caller"), "test",
                                 "worse", QUICK, {"stand_in": file_for("prelims", "tight")}, path, say=said.append)
    assert not accepted and "current submission" in why_not[0]
    assert [e["event"] for e in ledger.entries(path)] == ["opened", "refused"]
    assert not any("stand_in" in line for line in said)     # held-out bots stay unseen after a failure


def test_gate_requires_beating_every_held_out_bot(tmp_path):
    """Better than the current bot is not enough."""
    path = tmp_path / "ledger.jsonl"
    accepted, why_not = run_gate("prelims", file_for("prelims", "adaptive"), file_for("prelims", "random"), "test",
                                 "adaptive", QUICK, {"stand_in": f"{file_for('prelims', 'pot_odds')}@MINIMAL"}, path, say=lambda *a: None)
    assert not accepted and "held-out opponent stand_in" in why_not[0]


def test_gate_stops_unsafe_bots_before_using_seeds(tmp_path):
    path = tmp_path / "ledger.jsonl"
    crasher = build("prelims", "tests.arena_bots:Crasher", "crasher")
    accepted, why_not = run_gate("prelims", crasher, file_for("prelims", "random"), "test", "unsafe", QUICK, {}, path,
                                 say=lambda *a: None)
    assert not accepted and "not safe" in why_not[0] and ledger.entries(path) == []


class FakeArena:
    """Stands in for the arena, so that every rule of the gate can be tested quickly and exactly.

    `table` maps (first bot, second bot) to (chips per hand, share of matches won).
    """

    def __init__(self, table, path, errors=0):
        self.table, self.path, self.errors, self.played, self.seeds = table, path, errors, [], []

    def play_all(self, stage, jobs, workers=None, hands=1000, cache=True):
        assert ledger.entries(self.path)[-1]["event"] == "opened"       # recorded before it is played
        pairs = []
        for i, (a, b, seed) in enumerate(jobs):
            a, b = pathlib.Path(a).stem, pathlib.Path(b).stem
            self.played.append((a, b))
            self.seeds.append(seed)
            gain, rate = self.table[a, b]
            side = {k: 0 for k in duels.SUMMED} | {"seconds": 1.0, "slowest": 0.01, "crash": None}
            pairs.append({"seed": seed, "hands": hands, "per_hand": gain + (i % 5 - 2) * 0.1, "fair_per_hand": gain,
                          "score": 1.0 if (i % 20) < rate * 20 else 0.0, "ids": [seed, seed], "chips": [0, 0],
                          "var_alone": 2.0, "var_both": 0.5, "a": side | {"errors": self.errors}, "b": side})
        return pairs


@pytest.mark.parametrize("table, errors, problem", [
    ({}, 0, None),
    ({("cand", "cur"): (0.0, 0.5)}, 0, "does not clearly beat the current submission (unclear)"),
    ({("cand", "cur"): (-3.0, 0.4)}, 0, "does not clearly beat the current submission (worse)"),
    ({("cand", "cur"): (5.0, 0.4)}, 0, "does not clearly beat the current submission"),     # chips but not matches
    ({("cand", "held"): (0.0, 0.5)}, 0, "does not clearly beat held-out opponent held (unclear)"),
    ({("cand", "held"): (2.0, 0.6), ("cur", "held"): (9.0, 1.0)}, 0, "worse than the current submission against held"),
    ({}, 1, "errors, hangs or invalid actions"),
])
def test_every_rule_of_the_gate(tmp_path, monkeypatch, table, errors, problem):
    path = tmp_path / "ledger.jsonl"
    results = {("cand", "cur"): (4.0, 0.7), ("cand", "held"): (4.0, 0.8), ("cur", "held"): (3.0, 0.8)} | table
    arena = FakeArena(results, path, errors)
    monkeypatch.setattr("tools.gate.play_all", arena.play_all)
    monkeypatch.setattr("tools.gate.certify", lambda *a: {"matches": 2, "matches_with_failures": 0, "errors": 0,
                                                          "longest_match_s": 1.0, "slowest_decision_s": 0.01, "failures": {}})
    files = {}
    for name in ("cand", "cur", "held"):
        files[name] = tmp_path / f"{name}.py"
        files[name].write_text(name)
    accepted, reasons = run_gate("prelims", files["cand"], files["cur"], "test", "rule", Rules(),
                                 {"held": files["held"]}, path, say=lambda *a: None)
    assert accepted == (problem is None)
    assert problem is None or any(problem in r for r in reasons), reasons
    assert ledger.entries(path)[-1]["event"] == ("accepted" if accepted else "refused")
    # The held-out bot is only shown to candidates that beat the current submission, on equal deals.
    met = arena.played.count(("cand", "held"))
    assert met == arena.played.count(("cur", "held"))
    assert (met > 0) == (not any("current submission (" in r for r in reasons))
    assert len(set(arena.seeds)) == len(arena.seeds) - met


def test_gate_refuses_the_same_file(tmp_path):
    f = file_for("prelims", "caller")
    with pytest.raises(SystemExit):
        run_gate("prelims", f, f, "test", "same", QUICK, {}, tmp_path / "l.jsonl")


def test_comparison_uses_the_same_deals():
    ours, theirs = [{"score": 1.0}, {"score": 0.5}, {"score": 1.0}], [{"score": 0.5}, {"score": 0.0}, {"score": 0.5}]
    assert compare(ours, theirs, 1.0) == (0.5, 0.5, 0.5)
    with pytest.raises(ValueError):
        compare(ours, theirs[:2], 1.0)


def test_same_play_check(tmp_path):
    """Comments may change; a single different decision may not."""
    old = file_for("prelims", "tight")
    same, other = tmp_path / "same.py", tmp_path / "other.py"
    same.write_text(old.read_text().replace("Waits for good hands", "Waits for strong hands"))
    other.write_text(old.read_text().replace("s > 0.90:", "s > 0.80:"))
    assert same.read_text() != old.read_text() != other.read_text()
    rules = Rules(hands=120)
    assert same_play("prelims", same, old, rules, pairs=2)
    assert not same_play("prelims", other, old, rules, pairs=2)


# --- reports ----------------------------------------------------------------------------------

def test_report_shows_everything_asked_for():
    me, names = file_for("prelims", "pot_odds"), ["caller", "maniac"]
    rows = {n: summary(play_all("prelims", [(me, file_for("prelims", n), f"r{i}") for i in range(3)], hands=60))
            for n in names}
    text = matchup_table("pot_odds", rows)
    for part in ("match win rate", "chips per hand", "95% intervals", "Worst matchup", "slowest", "s/match", "fallbacks"):
        assert part in text
    table = {("a", "b"): rows["caller"], ("b", "a"): rows["maniac"]}
    assert "worst matchup" in cross_table(["a", "b"], table)
    json.dumps(rows)
