"""Expected chips of every sensible action, given what they may hold and how they react.

The last round is worked out in full. Before it, the value of betting still to come is taken
from the solved simplified game (toolkit/worth_data.py): strong hands win far more than their
equity in the present pot, weak ones less, and acting last helps.
"""
from dataclasses import dataclass, replace

import numpy as np

from toolkit.actions import CALL, CHECK, FOLD, raise_to


@dataclass(frozen=True)
class Tuning:
    sizes: tuple = (0.4, 0.75, 1.25, 2.0)   # bets considered, as shares of the pot
    faith: float = 1.0          # how far to believe the solved game about later betting; 0 = ignore it
    shaky: float = 0.02         # actions this close in value (share of the pot) are mixed
    ahead: bool = True          # when checking, consider raising if they then bet


def _average(total, won):
    """A share of their hands and our average chance to win against it."""
    return float(total), float(won) / float(total) if total > 1e-12 else 0.0


def _read(curve, equity):
    """A curve given at 0, 0.05 ... 1, read in between."""
    at = min(int(equity * 20), 19)
    return curve[at] + (equity * 20 - at) * (curve[at + 1] - curve[at])


class Advisor:
    def __init__(self, variant, tuning=Tuning()):
        self.variant = variant
        self.tuning = tuning

    def values(self, obs, weights, places, wins, them, targets=None):
        """[(action, value in chips)] compared with folding now, which is worth 0.

        For each hand they may hold: its probability, its place among all hands, and our
        chance to win against it. `them` predicts their reactions: anything with the methods
        if_we_wait, if_we_bet and usual_bet, see tracker.py. `targets`: bets to consider, if not
        the usual ones.
        """
        t, variant = self.tuning, self.variant
        pot, owed = obs.pot, obs.to_call
        later = variant.rounds_left(obs.street)
        left = min(obs.my_stack, obs.opp_stack)

        def worth(equity, rounds, to_be=pot + owed):
            """Share of a pot of this size we expect in the end, including later betting."""
            if rounds == 0 or variant.worth is None:
                return equity
            most = max(k for k, _ in variant.worth)         # rounds to come that the table covers
            solved = _read(variant.worth[min(rounds, most), not obs.is_bb], equity)
            # With little left to bet, later rounds hardly matter.
            depth = min(1.0, max(0.0, left - (to_be - pot - owed) / 2) / (2.0 * to_be))
            return equity + t.faith * depth * (solved - equity)

        def wait(cost):
            """We check, or limp in for `cost`, and they may still bet behind us."""
            full, most = pot + cost, min(obs.my_stack - cost, obs.opp_stack)
            bets = weights * them.if_we_wait(obs, places, most > 0)
            bet_share, against_bet = _average(bets.sum(), bets @ wins)
            checks = weights - bets
            _, against_check = _average(checks.sum(), checks @ wins)
            size = min(them.usual_bet(obs) * full, most)
            if_bet = max(0.0, worth(against_bet, later, full + 2 * size) * (full + 2 * size) - size)
            if t.ahead and bet_share > 0.05 and 0 < size < most:
                then = self._after_their_bet(obs, cost, int(size))
                if_bet = max(if_bet, *self._bet_values(then, self._targets(then), bets / bets.sum(), places, wins, them,
                                                       worth, later, ahead=True))
            return bet_share * if_bet + (1 - bet_share) * worth(against_check, later) * full - cost

        everyone = float(weights @ wins)
        found = []
        if owed == 0:
            found.append((CHECK, worth(everyone, later) * pot if variant.check_ends_round(obs) else wait(0)))
        else:
            found.append((FOLD, 0.0))
            all_in = obs.my_stack <= owed or obs.opp_stack == 0
            if all_in or variant.call_ends_round(obs):
                found.append((CALL, worth(everyone, 0 if all_in else later) * (pot + owed) - owed))
            else:
                found.append((CALL, wait(owed)))

        if "raise" in obs.kinds and targets != []:
            targets = self._targets(obs) if targets is None else targets
            found += zip(map(raise_to, targets), self._bet_values(obs, targets, weights, places, wins, them, worth, later))
        return found

    def _after_their_bet(self, obs, cost, size):
        """The situation we would be in if we check (or limp for `cost`) and they bet `size`."""
        mine, theirs, wager = obs.my_stack - cost, obs.opp_stack - size, obs.my_wager + cost
        most = min(mine, theirs + size)
        return replace(obs, my_stack=mine, opp_stack=theirs, my_wager=wager, opp_wager=obs.opp_wager + size,
                       pot=obs.pot + cost + size, to_call=size, raise_max=wager + most,
                       raise_min=wager + min(most, size + max(size, self.variant.limits.big_blind)))

    def _targets(self, obs):
        base = obs.pot + obs.to_call
        wanted = {min(obs.raise_max, max(obs.raise_min, obs.opp_wager + int(z * base))) for z in self.tuning.sizes}
        if obs.raise_max - obs.opp_wager <= 2.5 * base:
            wanted.add(obs.raise_max)
        # A bet that leaves almost nothing behind may as well be all-in.
        return sorted({obs.raise_max if to > 0.85 * obs.raise_max else to for to in wanted})

    def _bet_values(self, obs, targets, weights, places, wins, them, worth, later, ahead=False):
        """What it is worth to bet or raise to each of `targets`."""
        pot = obs.pot
        costs, extras = [to - obs.my_wager for to in targets], [to - obs.opp_wager for to in targets]   # ours, theirs
        left = [min(obs.my_stack - c, obs.opp_stack - e) for c, e in zip(costs, extras)]    # behind, if they call
        reply = them.if_we_bet(obs, targets, places, np.array([e / (pot + c) for c, e in zip(costs, extras)]),
                               np.array([rest > 0 for rest in left]), ahead)
        won = weights * wins
        fold, call, call_won, push, push_won = (reply[kind] @ w for kind, w in (
            ("fold", weights), ("call", weights), ("call", won), ("raise", weights), ("raise", won)))
        values = []
        for i, (cost, extra, rest) in enumerate(zip(costs, extras, left)):
            full = pot + cost + extra
            called, against_call = _average(call[i], call_won[i])
            value = float(fold[i]) * pot + called * (worth(against_call, later if rest > 0 else 0, full) * full - cost)
            if rest > 0:
                raised, against_raise = _average(push[i], push_won[i])
                more = min(0.9 * full, rest)
                stay = worth(against_raise, later if rest > more else 0, full + 2 * more) * (full + 2 * more) - cost - more
                value += raised * max(-cost, stay)
            values.append(value)
        return values

    def tilt(self, baseline, found, pot, rng, firmness):
        """Play a balanced baseline [(action, chance)], tilted towards what we think is better against
        this opponent. An action that looks better by `firmness` times the pot is played about 2.7
        times as often as in the baseline, compared with the other. So we never do what the baseline
        rules out, and small or doubtful differences change little."""
        value = dict(found)
        best = max(value[a] for a, _ in baseline)
        odds = [chance * np.exp((value[a] - best) / max(1e-9, firmness * pot)) for a, chance in baseline]
        return rng.choices([a for a, _ in baseline], odds)[0]

    def choose(self, found, pot, rng):
        """The best action, mixed with others that are almost as good so we stay hard to read."""
        best = max(v for _, v in found)
        scale = max(1e-9, self.tuning.shaky * pot)
        odds = [np.exp((v - best) / scale) if v > best - 4 * scale else 0.0 for _, v in found]
        return rng.choices([a for a, _ in found], odds)[0]
