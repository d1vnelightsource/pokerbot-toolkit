"""How well do we read the opponent's hand in real matches?

    python -m tools.measure_reading --stage prelims --against tight,pot_odds,regulars --matches 6

At every decision after the first betting round our bot has a chance to win in mind, based on the
hands it thinks the opponent may hold. The arena knows their real hand, so we can compare with our true
chance.

  * "they bet: said, was": our average estimate when we face a bet, and our real average chance. If we
    say much more than it was, we pay off their bets. Look at this first in a new game: it once showed
    that we took everyone's hands for average although they had folded the bad ones.
  * "gain": how much smaller our squared error is than that of someone who sees the same cards but
    ignores everything the opponent did. The first hands of a match and the later ones are shown
    apart, to see what learning adds.

For games with shared cards in which nobody gets new private cards.
"""
import argparse
import os

import numpy as np

from arena import fast
from arena.duels import _pool, fixed_copy
from arena.official import STAGES
from arena.roster import file_for
from arena.stats import mean_interval
from toolkit.cards import to_mask
from toolkit.config import LIMITS

EARLY = 100     # hands


def watch(job, hands=LIMITS.hands):
    """One match. A row per decision: hand number, street, do we face a bet?, our estimate, our true chance
    and the estimate of someone who ignores all actions."""
    stage, ours, theirs, seed = job
    rows, held, real = [], {}, fast.new_player

    def spy(entry, match_seed):
        player = real(entry, match_seed)
        if str(entry) == ours:
            bot, look = player.strategy, player.strategy.look

            def looking(obs, effort):
                opp, places, wins = look(obs, effort)
                if obs.street in bot.variant.rounds[1:] and obs.hand_num in held:
                    mine, board = to_mask(obs.hand), to_mask(obs.board)
                    crowd, chance = bot.tracker.knowledge._wins[board]
                    shown = to_mask(obs.opp_cards)
                    possible = ((crowd & (mine | board)) == 0) & ((crowd & shown) == shown)
                    theirs = np.array([held[obs.hand_num] & ~board])        # they may have thrown a card onto it
                    truth = bot.odds.against_each(mine, board, theirs, bot.variant.board_cards, runouts=200, max_s=1.0)[0]
                    rows.append((obs.hand_num, bot.variant.rounds.index(obs.street), obs.to_call > 0,
                                 float(opp.weights @ wins), truth, float(chance[possible].mean())))
                return opp, places, wins
            bot.look = looking
        else:
            start = player.on_hand_start

            def starting(info, state):
                held[info.round_num] = to_mask(state.my_hand)
                return start(info, state)
            player.on_hand_start = starting
        return player
    fast.new_player = spy
    try:
        fast.play_match(stage, ours, theirs, seed, hands)
    finally:
        fast.new_player = real
    return np.array(rows)


def gain(matches, keep):
    """Reduction of the squared error, with a 95% interval over matches."""
    chosen = [m[keep(m[:, 0])] for m in matches if len(m)]
    chosen = [m for m in chosen if len(m) >= 20]
    if len(chosen) < 2:
        return None
    error = lambda m, column: (m[:, column] - m[:, 4]) ** 2
    base = np.concatenate([error(m, 5) for m in chosen]).mean()
    return mean_interval([float((error(m, 5) - error(m, 3)).mean() / base) for m in chosen])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", choices=STAGES, default="prelims")
    ap.add_argument("--bot", default="bots.core:Core")
    ap.add_argument("--against", default="random,maniac,caller,tight,pot_odds,bluff_heavy,adaptive,deceiver,regulars")
    ap.add_argument("--matches", type=int, default=6)
    ap.add_argument("--hands", type=int, default=LIMITS.hands)
    ap.add_argument("--effort", choices=("FULL", "REDUCED"), default="REDUCED")
    a = ap.parse_args()
    ours, names = fixed_copy(f"{file_for(a.stage, a.bot)}@{a.effort}"), a.against.split(",")
    jobs = [(a.stage, ours, fixed_copy(f"{file_for(a.stage, n)}@MINIMAL"), f"reading-{i}") for n in names for i in range(a.matches)]
    with _pool(os.cpu_count()) as pool:
        found = list(pool.map(watch, jobs, [a.hands] * len(jobs)))
    print(f"{'':14s}{'gain, first ' + str(EARLY) + ' hands':>28s}{'gain, later hands':>28s}   they bet: said, was")
    for i, n in enumerate(names):
        matches = found[i * a.matches:(i + 1) * a.matches]
        cells = [gain(matches, keep) for keep in (lambda h: h <= EARLY, lambda h: h > EARLY)]
        text = "".join(f"{c[0]:+12.1%} [{c[1]:+.0%}, {c[2]:+.0%}]".rjust(28) if c else f"{'too few':>28s}" for c in cells)
        rows, streets = np.concatenate([m for m in matches if len(m)]), []
        for street in range(1, int(rows[:, 1].max()) + 1):
            faced = rows[(rows[:, 1] == street) & (rows[:, 2] > 0)]
            streets.append(f"{faced[:, 3].mean():.2f}, {faced[:, 4].mean():.2f} ({len(faced)})" if len(faced) >= 30 else "too few")
        print(f"{n.split(':')[-1]:14s}{text}   " + "   ".join(streets))


if __name__ == "__main__":
    main()
