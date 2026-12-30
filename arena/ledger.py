"""The record of every acceptance attempt, and the source of one-use seeds.

An attempt is written down BEFORE it is played, so a run that is stopped halfway still
uses up its seeds and still shows in the record. Nothing is ever removed.
"""
import datetime
import json
import subprocess

from arena.official import ROOT

LEDGER = ROOT / "arena" / "ledger.jsonl"


def entries(path=LEDGER):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def _commit():
    run = lambda *cmd: subprocess.run(["git", *cmd], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    return run("rev-parse", "--short", "HEAD") + ("+changes" if run("status", "--porcelain") else "")


def write(entry, path=LEDGER):
    entry = {"time": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), **entry}
    with open(path, "a") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def open_attempt(details, path=LEDGER):
    """Record a new attempt. Returns its number, which makes its seeds unique."""
    number = 1 + max((e["attempt"] for e in entries(path) if "attempt" in e), default=0)
    write({"event": "opened", "attempt": number, "code": _commit(), **details}, path)
    return number


def gate_seeds(attempt, label):
    """Endless supply of seeds that belong to this attempt and this matchup only."""
    i = 0
    while True:
        yield f"gate-{attempt}-{label}-{i}"
        i += 1


def tries_since_acceptance(stage, path=LEDGER):
    """How many changes to the bot of this game have been tried since the last one was accepted. The
    more tries, the more likely it is that one of them passes by luck."""
    tries = 0
    for e in entries(path):
        if e.get("stage") != stage:
            continue
        if e["event"] == "opened":
            tries += 1
        elif e["event"] == "accepted" or e["event"] == "founded":
            tries = 0
    return tries
