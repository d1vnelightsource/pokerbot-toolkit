"""Play our strategy against Slumbot, a strong public Hold'em bot, over its public API.

    python -m tools.slumbot --hands 500 --out results/slumbot.json

This is a test script and never part of a submission: our bot makes no network calls. It
plays one hand at a time, without logging in. Slumbot plays plain Hold'em with 200 big
blinds and deals its own cards, so we can't replay deals with the seats swapped, and
results are noisy: even with the luck of the deal removed, 1,500 hands leave an error of
almost one big blind per hand. Always folding would lose 0.75.
"""
import argparse
import json
import pathlib
import ssl
import time
import urllib.request
from collections import namedtuple
from types import SimpleNamespace

import numpy as np

from arena.luck import luck_of_deals
from arena.stats import mean_interval
from bots.core import Core
from toolkit.cards import to_mask
from toolkit.config import Limits
from toolkit.safe import SafeBot
from variants.plain_holdem import PlainHoldem

HOST = "https://slumbot.com/slumbot/api/"
STREETS = PlainHoldem.rounds
LIMITS = Limits(stack=20000, small_blind=50, big_blind=100, hands=100000, bank_s=1e6, target_s=1e6)
ACTIONS = SimpleNamespace(**{name: namedtuple(name, fields) for name, fields in (
    ("ActionFold", []), ("ActionCheck", []), ("ActionCall", []), ("ActionRaise", ["amount"]))})


def ask(what, data):
    request = urllib.request.Request(HOST + what, json.dumps(data).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30, context=ssl.create_default_context()) as reply:
        answer = json.load(reply)
    if "error_msg" in answer:
        raise RuntimeError(answer["error_msg"])
    return answer


def follow(action, limits=LIMITS):
    """Replay an action string such as "b200c/kb300". Returns (street number, chips each player
    has left, wagers on this street, who acts next); player 0 is the small blind."""
    stacks = [limits.stack - limits.small_blind, limits.stack - limits.big_blind]
    wagers, street, actor, i = [limits.small_blind, limits.big_blind], 0, 0, 0
    while i < len(action):
        c, i = action[i], i + 1
        if c == "/":
            street, wagers, actor = street + 1, [0, 0], 1
            continue
        if c == "b":
            j = i
            while i < len(action) and action[i].isdigit():
                i += 1
            to = int(action[j:i])
        else:
            to = wagers[1 - actor] if c == "c" else wagers[actor]
        stacks[actor] -= to - wagers[actor]
        wagers[actor] = to
        actor = 1 - actor
    return street, stacks, wagers, actor


def as_state(reply, over=False):
    """Slumbot's reply in the shape of the organisers' PokerState."""
    me = reply["client_pos"] ^ 1                # they count the big blind as 0
    street, stacks, wagers, _ = follow(reply["action"])
    owed = max(0, wagers[1 - me] - wagers[me])
    kinds = {ACTIONS.ActionFold, ACTIONS.ActionCall} if owed else {ACTIONS.ActionCheck}
    if min(stacks) > 0 and stacks[me] > owed:
        kinds.add(ACTIONS.ActionRaise)
    most = min(stacks[me], stacks[1 - me] + owed)
    least = min(most, owed + max(owed, LIMITS.big_blind))
    return SimpleNamespace(
        is_terminal=over, street=STREETS[min(street, 3)], my_hand=reply["hole_cards"], board=reply["board"],
        # Slumbot reveals its cards even after a fold. We look only at a real showdown.
        opp_shown=(reply.get("bot_hole_cards") or []) if over and not reply["action"].endswith("f") else [],
        my_chips=stacks[me], opp_chips=stacks[1 - me],
        my_wager=wagers[me], opp_wager=wagers[1 - me], pot=2 * LIMITS.stack - sum(stacks), cost_to_call=owed,
        is_bb=me == 1, legal_actions=kinds, raise_bounds=(wagers[me] + least, wagers[me] + most),
        payoff=reply.get("winnings") or 0)


class ShownHoldem(PlainHoldem):
    def opp_cards(self, state):
        return state.opp_shown


def play(hands, say=print, strategy=Core):
    variant = ShownHoldem(LIMITS)
    bot = SafeBot(strategy(variant), variant, ACTIONS, LIMITS)
    token, results, score, log = None, [], 0, []
    for number in range(1, hands + 1):
        reply = ask("new_hand", {"token": token} if token else {})
        token = reply.get("token", token)
        info = lambda: SimpleNamespace(bankroll=score, time_bank=1e6, round_num=number)
        bot.on_hand_start(info(), as_state(reply))
        while reply.get("winnings") is None:
            move = bot.get_move(info(), as_state(reply))
            word = {"ActionFold": "f", "ActionCheck": "k", "ActionCall": "c"}.get(type(move).__name__)
            reply = ask("act", {"token": token, "incr": word or f"b{move.amount}"})
            token = reply.get("token", token)
        score += reply["winnings"]
        bot.on_hand_end(info(), as_state(reply, over=True))
        results.append(reply["winnings"])
        log.append({k: reply.get(k) for k in ("client_pos", "hole_cards", "board", "bot_hole_cards", "action", "winnings")}
                   | {"expert_chance": round(bot.strategy.tracker.belief("expert"), 3)})
        if number % 100 == 0:
            say(f"{number:5d} hands: {score / number / LIMITS.big_blind:+.2f} big blinds a hand", flush=True)
    return results, log, bot.stats


def fair(hands, stack=LIMITS.stack):
    """Results in big blinds with the luck of the deal removed (see arena/luck.py). Slumbot shows
    both hands after every hand, so the luck of each community card can be computed."""
    rng, results = np.random.default_rng(1), []
    for h in hands:
        deals, known, text = [], 0, ""
        for street, word in enumerate(h["action"].split("/")):
            board = to_mask(h["board"][:(0, 3, 4, 5)[street]])
            if board != known:
                deals.append((known, board, 2 * stack - sum(follow(text)[1])))
                known = board
            text += word + "/"
        cards = [to_mask(h["hole_cards"]), to_mask(h["bot_hole_cards"])]
        results.append((h["winnings"] - luck_of_deals(cards, deals, 5, rng)) / LIMITS.big_blind)
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hands", type=int, default=200)
    ap.add_argument("--out")
    a = ap.parse_args()
    started = time.time()
    results, log, stats = play(a.hands)
    played = [round(x, 2) for x in mean_interval([r / LIMITS.big_blind for r in results])]
    without_luck = [round(x, 2) for x in mean_interval(fair(log))]
    summary = {"hands": len(results), "big_blinds_per_hand": played, "with_luck_removed": without_luck,
               "errors": stats["errors"], "fallback": stats["fallback"],
               "repaired": stats["repaired"], "slowest_ms": round(stats["slowest_ms"], 1), "seconds": round(time.time() - started)}
    print(json.dumps(summary))
    if a.out:
        pathlib.Path(a.out).write_text(json.dumps({"summary": summary, "hands": log}))


if __name__ == "__main__":
    main()
