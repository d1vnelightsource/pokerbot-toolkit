"""The acceptance gate: may this change replace our submission?

    python -m tools.gate --strategy bots.pot_odds:PotOdds --name pot_odds --why "first bot that uses odds"

A change is accepted only if, on seeds never used before,
  1. it plays clean matches in the organisers' real engine, on time,
  2. it beats our current submission,
  3. it beats every held-out opponent, and
  4. it does no worse against any of them than the current submission does.
"Beats" means it wins chips per hand with 95% confidence AND wins at least half the matches.
Chips are the sensitive measure, because swapping seats cancels most of the luck; the second
condition rules out bots that lose most matches but win a few huge ones.

Every attempt is recorded in arena/ledger.jsonl, whether it passes or not.

For interim uploads against the clock use --quick (see QUICK below).

For the very first bot of a new game use --first: there is nothing to beat yet, so it only has
to be safe in the real engine.

For changes that are not meant to alter play (clean-ups, safety fixes), use --same-play: the
new file must then make exactly the same moves as the old one, and no seeds are used up.
"""
import argparse
import hashlib
import os
import shutil
from dataclasses import dataclass

from arena import ledger
from arena.duels import play_all, summary
from arena.games import GAMES
from arena.official import STAGES
from arena.report import chips, percent
from arena.roster import HELD_OUT, POOL, VERSIONS, build, file_for, past_versions
from arena.stats import FOUR_LOOKS, mean_interval, win_interval
from toolkit.config import LIMITS
from tools.certify import certify


@dataclass(frozen=True)
class Rules:
    looks: int = 4                  # results are checked at most this often, see arena/stats.py
    wider: float = FOUR_LOOKS
    pairs: int = 50                 # pairs per look against the current submission
    held_out_pairs: int = 25        # pairs per look against each held-out bot
    hands: int = LIMITS.hands
    official_matches: int = 24      # real-engine matches, against a random opponent
    effort: str = ""                # such as "@MINIMAL", to save time


# For interim uploads when hours count. The same rules and error limits, but fewer matches per look
# and little thinking, so it takes minutes and notices only big improvements.
QUICK = Rules(pairs=10, held_out_pairs=6, official_matches=12, effort="@MINIMAL")


def judge(pairs, wider):
    """better, worse or unclear, for the first bot of these pairs."""
    _, low, high = mean_interval([p["per_hand"] for p in pairs], wider)
    rate, _, rate_high = win_interval([p["score"] for p in pairs], wider)
    if low > 0 and rate >= 0.5:
        return "better"
    return "worse" if high < 0 or rate_high < 0.5 else "unclear"


def duel(stage, a, b, seeds, per_look, rules, workers=None):
    """Play until it is clear which bot is better, or the looks run out."""
    pairs, verdict = [], "unclear"
    for _ in range(rules.looks):
        jobs = [(f"{a}{rules.effort}", f"{b}{rules.effort}", next(seeds)) for _ in range(per_look)]
        pairs += play_all(stage, jobs, workers, rules.hands, cache=False)
        verdict = judge(pairs, rules.wider)
        if verdict != "unclear":
            break
    return pairs, verdict


def compare(ours, theirs, wider):
    """Difference in win rate between two bots that met the same opponent on the same deals."""
    return mean_interval([x["score"] - y["score"] for x, y in zip(ours, theirs, strict=True)], wider)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def run_gate(stage, candidate, current, why, name, rules=Rules(), held_out=None, path=ledger.LEDGER,
             workers=None, say=print):
    """Returns (accepted, reasons for refusal). Writes the ledger."""
    held_out = {n: file_for(stage, n, gate=True) for n in HELD_OUT} if held_out is None else held_out
    if sha(candidate) == sha(current):
        raise SystemExit("The candidate is identical to the current submission.")
    refused, found = [], {}

    # 1. Safety first: it is quick, and a bot that fails here must not use up seeds.
    clean = certify(stage, candidate, file_for(stage, "random"), rules.official_matches,
                    workers or os.cpu_count(), f"gate-safety-{sha(candidate)}", rules.hands)
    say(f"1. Real engine: {clean['matches']} matches, {clean['matches_with_failures']} with failures, "
        f"slowest reply {clean['slowest_decision_s'] * 1000:.0f} ms, longest match {clean['longest_match_s']:.1f} s")
    if (clean["matches_with_failures"] or clean.get("errors") or clean.get("hard_stops")
            or clean["longest_match_s"] > LIMITS.promise_s):
        say(f"   Not clean: {clean['failures']}, errors {clean.get('errors')}, hangs {clean.get('hard_stops')}. "
            "Stopped before using any seeds.")
        return False, ["not safe in the real engine"]

    attempt = ledger.open_attempt({"stage": stage, "name": name, "why": why, "candidate": sha(candidate),
                                   "current": sha(current), "try": 1 + ledger.tries_since_acceptance(stage, path)}, path)

    # 2. Head to head.
    pairs, verdict = duel(stage, candidate, current, ledger.gate_seeds(attempt, "current"), rules.pairs, rules, workers)
    s = summary(pairs, rules.wider)
    found["current"] = {k: s[k] for k in ("matches", "win_rate", "chips_per_hand")}
    say(f"2. Current submission: {s['matches']} matches, won {percent(s['win_rate'])}, "
        f"chips per hand {chips(s['chips_per_hand'])}: {verdict}")
    if verdict != "better":
        refused.append(f"does not clearly beat the current submission ({verdict})")
    troubles = s["problems"] + s["errors"] + s["hard_stops"]

    # 3 and 4. Held-out opponents, until it fails.
    for label, opponent in held_out.items():
        if refused:
            break                       # the verdict is certain: save the time
        pairs, verdict = duel(stage, candidate, opponent, ledger.gate_seeds(attempt, label),
                              rules.held_out_pairs, rules, workers)
        before = play_all(stage, [(f"{current}{rules.effort}", f"{opponent}{rules.effort}", p["seed"]) for p in pairs],
                          workers, rules.hands, cache=False)
        s, gap = summary(pairs, rules.wider), compare(pairs, before, rules.wider)
        troubles += s["problems"] + s["errors"] + s["hard_stops"]
        found[label] = {"matches": s["matches"], "win_rate": s["win_rate"], "chips_per_hand": s["chips_per_hand"],
                        "gain_over_current": gap}
        say(f"3. {label}: {s['matches']} matches, won {percent(s['win_rate'])}, chips per hand "
            f"{chips(s['chips_per_hand'])}: {verdict}\n"
            f"4.    matches won, compared with the current submission: {gap[0]:+.1%} [{gap[1]:+.1%}, {gap[2]:+.1%}]")
        if verdict != "better":
            refused.append(f"does not clearly beat held-out opponent {label} ({verdict})")
        if gap[2] < 0:
            refused.append(f"worse than the current submission against {label}")
    if troubles:
        refused.append(f"{troubles} errors, hangs or invalid actions")

    ledger.write({"event": "refused" if refused else "accepted", "attempt": attempt, "stage": stage, "name": name,
                  "candidate": sha(candidate), "reasons": refused, "results": found}, path)
    return not refused, refused


def same_play(stage, candidate, current, rules=Rules(), pairs=5, workers=None):
    """Does the new file make exactly the same moves as the old one, against the whole pool?"""
    files = [file_for(stage, n) for n in POOL]
    jobs = [(bot, f, f"same-{i}") for bot in (candidate, current) for f in files for i in range(pairs)]
    played = play_all(stage, jobs, workers, rules.hands)
    half = len(played) // 2
    return all(x["ids"] == y["ids"] and x["chips"] == y["chips"] for x, y in zip(played[:half], played[half:]))


def promote(stage, candidate, name):
    """Freeze an accepted bot as the next version and make it the submission."""
    number = 1 + max((int(v[1:3]) for v in past_versions(stage)), default=0)
    version = VERSIONS / f"v{number:02d}_{stage}_{name}.py"
    VERSIONS.mkdir(exist_ok=True)
    shutil.copyfile(candidate, version)
    shutil.copyfile(candidate, GAMES[stage].upload)
    return version


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", choices=STAGES, default="prelims")
    ap.add_argument("--strategy", required=True, help="module:Class of the change")
    ap.add_argument("--name", required=True, help="short name for the version")
    ap.add_argument("--why", required=True, help="what changed, for the record")
    ap.add_argument("--first", action="store_true")
    ap.add_argument("--quick", action="store_true", help="fewer matches and less thinking, for interim uploads")
    ap.add_argument("--same-play", action="store_true")
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    args = ap.parse_args()
    candidate, submission = build(args.stage, args.strategy, f"candidate_{args.name}"), GAMES[args.stage].upload

    if args.first:
        if submission.exists():
            raise SystemExit(f"{submission} exists already. Changes to it must pass the full gate.")
        clean = certify(args.stage, candidate, file_for(args.stage, "random"), 100, args.workers, "first")
        if clean["matches_with_failures"]:
            raise SystemExit(f"Refused: {clean['matches_with_failures']} of 100 matches with failures.")
        version = promote(args.stage, candidate, args.name)
        ledger.write({"event": "founded", "stage": args.stage, "name": version.stem, "why": args.why,
                      "candidate": sha(candidate)})
        print(f"100 clean matches. {version.name} is now {submission.name}.")
        return

    if args.same_play:
        clean = certify(args.stage, candidate, file_for(args.stage, "random"), 24, args.workers, "same-play")
        same = same_play(args.stage, candidate, submission, workers=args.workers)
        print(f"Real engine: {clean['matches_with_failures']} of {clean['matches']} matches with failures. "
              f"Same moves as the current submission: {'yes' if same else 'NO'}.")
        if not same or clean["matches_with_failures"]:
            raise SystemExit("Refused. If the change alters play on purpose, run the full gate.")
        latest = [*past_versions(args.stage).values()][-1]
        ledger.write({"event": "refreshed", "stage": args.stage, "name": latest.stem, "why": args.why,
                      "before": sha(submission), "after": sha(candidate)})
        shutil.copyfile(candidate, latest)
        shutil.copyfile(candidate, submission)
        print(f"Accepted as the same play. {latest.name} and the submission are updated.")
        return

    accepted, refused = run_gate(args.stage, candidate, submission, args.why, args.name, workers=args.workers,
                                 rules=QUICK if args.quick else Rules())
    if not accepted:
        raise SystemExit("REFUSED: " + "; ".join(refused))
    print(f"ACCEPTED as {promote(args.stage, candidate, args.name).name}. It is now {submission.name}.")


if __name__ == "__main__":
    main()
