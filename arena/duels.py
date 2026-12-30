"""Many matches at once: pairs of seat-swapped matches between any bots, on all cores.

Every pair depends only on the two bot files and its seed, so results are the same for
any number of workers. Finished pairs are kept in build/cache and never played twice.
"""
import hashlib
import json
import multiprocessing
import os
import pathlib
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

from arena.fast import play_match
from arena.games import GAMES, ROOT
from arena.stats import mean_interval, win_interval
from toolkit.config import LIMITS

CACHE = ROOT / "build" / "cache"
FIXED = ROOT / "build" / "fixed"
SUMMED = ("decisions", "repaired", "fallback", "errors", "hard_stops", "problems")


def _stop_with(parent):
    """Run in every worker: end it when the program it works for has been stopped. Otherwise the workers
    of a stopped experiment go on playing and slow down the next one."""
    def watch():
        while True:
            time.sleep(2)
            try:
                os.kill(parent, 0)          # sends nothing, only asks whether it still exists
            except OSError:
                os._exit(1)
    threading.Thread(target=watch, daemon=True).start()


def _pool(workers):
    """Worker processes. They start from a clean helper process, not as copies of this one,
    because copying a process that uses threads can hang."""
    if "forkserver" not in multiprocessing.get_all_start_methods():     # Windows
        return ProcessPoolExecutor(workers, multiprocessing.get_context("spawn"))
    context = multiprocessing.get_context("forkserver")
    context.set_forkserver_preload(["arena.fast"])
    return ProcessPoolExecutor(workers, context, initializer=_stop_with, initargs=(os.getpid(),))


def _score(chips):
    return 1.0 if chips > 0 else 0.5 if chips == 0 else 0.0


def play_pair(stage, file_a, file_b, seed, hands=LIMITS.hands):
    """The same deals twice, seats swapped. Everything is reported from both bots' view."""
    first = play_match(stage, file_a, file_b, seed, hands)
    second = play_match(stage, file_b, file_a, seed, hands)
    a, b = (first["bots"][0], second["bots"][1]), (first["bots"][1], second["bots"][0])
    side = lambda two: {
        "seconds": sum(x["seconds"] for x in two), "slowest": max(x["slowest"] for x in two),
        **{k: sum(x[k] for x in two) for k in SUMMED},
        "crash": two[0]["crash"] or two[1]["crash"]}
    chips = [a[0]["chips"], a[1]["chips"]]
    # How the luck of the cards cancels: spread per hand, alone and summed over both seats.
    luck = sum(first["luck"]) - sum(second["luck"])         # see arena/luck.py
    alone = sum(x * x for m in (first, second) for x in m["payoffs"]) / (2 * hands)
    both = sum((x - y) ** 2 for x, y in zip(first["payoffs"], second["payoffs"])) / (4 * hands)
    return {"seed": seed, "hands": hands, "chips": chips,
            "score": (_score(chips[0]) + _score(chips[1])) / 2,
            "per_hand": sum(chips) / (2 * hands), "fair_per_hand": (sum(chips) - luck) / (2 * hands),
            "var_alone": alone, "var_both": both,
            "ids": [first["actions_id"], second["actions_id"]], "a": side(a), "b": side(b)}


def fixed_copy(entry):
    """A copy of the bot file, named after its content, that nothing will ever change.

    Bot files are rebuilt all the time, for instance by the tests. Without this, an experiment
    would switch to the new version half way and file the results under the old one.
    """
    path, at, level = str(entry).partition("@")
    content = pathlib.Path(path).read_bytes()
    copy = FIXED / f"{hashlib.sha256(content).hexdigest()}.py"
    if not copy.exists():
        FIXED.mkdir(parents=True, exist_ok=True)
        temporary = copy.with_suffix(f".{os.getpid()}")
        temporary.write_bytes(content)
        temporary.replace(copy)
    return f"{copy}{at}{level}"


def _digest(entry):
    """Identifies a bot by the content of its file, plus its effort if one is set."""
    path, _, level = str(entry).partition("@")
    return hashlib.sha256(open(path, "rb").read()).hexdigest() + level


def _game_digest(stage):
    """Changes whenever the engine, its client code or the arena itself changes."""
    folder = GAMES[stage].folder
    parts = [folder / "engine.py", *sorted((folder / "bots" / "pkbot").glob("*.py")),
             *(ROOT / "arena" / name for name in ("fast.py", "duels.py", "luck.py"))]
    return hashlib.sha256("".join(_digest(p) for p in parts).encode()).hexdigest()


def flip(pair):
    """The same pair from the other bot's point of view. Its first match is the other's second."""
    return {**pair, "chips": [-c for c in pair["chips"][::-1]], "score": 1 - pair["score"],
            "per_hand": -pair["per_hand"], "fair_per_hand": -pair["fair_per_hand"], "ids": pair["ids"][::-1], "a": pair["b"], "b": pair["a"]}


def play_all(stage, jobs, workers=None, hands=LIMITS.hands, cache=True, progress=True):
    """`jobs` is a list of (file_a, file_b, seed). Returns the pairs in the same order."""
    game, copies, digests, results, todo = _game_digest(stage), {}, {}, {}, {}
    for job in jobs:
        for f in job[:2]:
            if str(f) not in copies:
                copies[str(f)] = fixed_copy(f)
                digests[copies[str(f)]] = _digest(copies[str(f)])
        a, b, seed = copies[str(job[0])], copies[str(job[1])], job[2]
        # A pair covers both seat orders, so A against B and B against A are the same work.
        flipped = digests[a] > digests[b]
        a, b = (b, a) if flipped else (a, b)
        key = hashlib.sha256(json.dumps([game, digests[a], digests[b], seed, hands]).encode()).hexdigest()
        results[job] = (key, flipped)
        todo.setdefault(key, (a, b, seed))

    done = {}
    if cache:
        for key in list(todo):
            path = CACHE / key[:2] / f"{key}.json"
            if path.exists():
                done[key] = json.loads(path.read_text())
                del todo[key]
    started = told = time.time()
    if todo:
        with _pool(min(workers or os.cpu_count(), len(todo))) as pool:
            running = {pool.submit(play_pair, stage, *job, hands): key for key, job in todo.items()}
            for future in as_completed(running):
                key = running[future]
                done[key] = future.result()
                if cache:
                    path = CACHE / key[:2] / f"{key}.json"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    temporary = path.with_suffix(f".{os.getpid()}")
                    temporary.write_text(json.dumps(done[key]))
                    temporary.replace(path)
                if progress and time.time() - told > 30:
                    told = time.time()
                    print(f"  {len(done)} of {len(todo) + len(done) - sum(k in done for k in todo)} pairs, "
                          f"{told - started:.0f} s", file=sys.stderr, flush=True)
    return [flip(done[key]) if flipped else done[key] for key, flipped in (results[job] for job in jobs)]


def summary(pairs, wider=1.0):
    """What a set of pairs between the same two bots says about the first one."""
    if len({p["seed"] for p in pairs}) != len(pairs):
        raise ValueError("the same deals were counted twice")
    matches = 2 * len(pairs)
    total = lambda side, key: sum(p[side][key] for p in pairs)
    alone, both = sum(p["var_alone"] for p in pairs), sum(p["var_both"] for p in pairs)
    return {
        "pairs": len(pairs), "matches": matches,
        "win_rate": win_interval([p["score"] for p in pairs], wider),
        "chips_per_hand": mean_interval([p["per_hand"] for p in pairs], wider),
        "fair_chips_per_hand": mean_interval([p["fair_per_hand"] for p in pairs], wider),   # luck removed
        "seconds_per_match": total("a", "seconds") / matches,
        "slowest_s": max(p["a"]["slowest"] for p in pairs),
        **{k: total("a", k) for k in SUMMED},
        "their_problems": total("b", "problems") + total("b", "errors") + total("b", "hard_stops"),
        # Share of the card luck that swapping seats cancelled, compared with two unrelated matches.
        "luck_removed": 1 - 2 * both / alone if alone else 0.0,
        "crash": next((p[s]["crash"] for p in pairs for s in "ab" if p[s]["crash"]), None),
    }
