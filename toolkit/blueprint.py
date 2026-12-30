"""The solved strategy for the simplified game, and how to follow a real hand through it.

The table answers: in this betting round, with a pot of this size, after these actions and
with a hand of this strength, how often should each action be played? It was computed
offline by tools/solve.py. Real bets are matched to the nearest size the table knows.
"""
import base64
import io
import math
import zlib

import numpy as np

from toolkit.actions import CALL, CHECK, FOLD, raise_to


class Blueprint:
    """One solved game: for each round, a table [situation, decision, strength step, action].

    A situation is the betting of all earlier rounds, one word per round: "0c kk" means raise,
    call, then two checks. k is a check, c a call, and a digit the size of a bet.
    """

    def __init__(self, text):
        with np.load(io.BytesIO(zlib.decompress(base64.b64decode(text)))) as data:
            count = int(data["rounds"])
            self.rounds = []
            for r in range(count):
                paths, menus = str(data[f"paths{r}"]).split("|"), str(data[f"menus{r}"]).split("|")
                self.rounds.append({
                    "situations": {x: i for i, x in enumerate(str(data[f"situations{r}"]).split("|"))},
                    "nodes": {p: (n, [self._action(a) for a in m.split(",")]) for n, (p, m) in enumerate(zip(paths, menus))},
                    "table": data[f"table{r}"].astype(float)})
        self.steps = self.rounds[0]["table"].shape[2]

    @staticmethod
    def _action(name):
        """'fold', 'call', 'check', 'all-in', or a bet as a share of the pot."""
        try:
            return float(name)
        except ValueError:
            return name

    @staticmethod
    def pack(rounds):
        """`rounds`: list of dicts with situations, paths, menus and table."""
        arrays = {"rounds": len(rounds)}
        for r, x in enumerate(rounds):
            arrays |= {f"situations{r}": "|".join(x["situations"]), f"paths{r}": "|".join(x["paths"]),
                       f"menus{r}": "|".join(",".join(m) for m in x["menus"]), f"table{r}": x["table"]}
        buffer = io.BytesIO()
        np.savez(buffer, **arrays)
        return base64.b64encode(zlib.compress(buffer.getvalue(), 9)).decode()

    def menu(self, r, situation, path):
        """Actions at this point of the round, or None if the table doesn't cover it."""
        node = self.rounds[r]["nodes"].get(path)
        return node[1] if node and situation in self.rounds[r]["situations"] else None

    def between(self, place):
        """Where hands of these places (0 to 1) lie between two steps of the table."""
        at = np.clip(np.atleast_1d(place) * self.steps - 0.5, 0, self.steps - 1)
        low = at.astype(int)
        return low, np.minimum(low + 1, self.steps - 1), (at - low)[:, None]

    def chances(self, r, situation, path, between):
        """How often to play each action of `menu`, for every hand: [hand, action]. `between`
        comes from the method of that name."""
        node, menu = self.rounds[r]["nodes"][path]
        rows = self.rounds[r]["table"][self.rounds[r]["situations"][situation], node, :, :len(menu)]
        # Blend neighbouring steps, so that strategy changes smoothly with strength.
        low, high, part = between
        mixed = rows.take(low, axis=0) * (1 - part) + rows.take(high, axis=0) * part + 1e-9
        return mixed / mixed.sum(axis=1, keepdims=True)


class Follower:
    """Keeps our place in the solved tree while a real hand is played."""

    def __init__(self, blueprint, variant):
        self.blueprint, self.variant = blueprint, variant
        self._between = None, None      # the last places asked about, and where they lie in the table
        self.start_hand()

    def start_hand(self):
        self.street, self.situation, self.path, self.lost = self.variant.rounds[0], "", "", False

    def _enter(self, street):
        if street != self.street:
            self.situation = f"{self.situation} {self.path}".strip()
            self.street, self.path = street, ""

    def _menu(self):
        if self.lost:
            return None
        return self.blueprint.menu(self.variant.rounds.index(self.street), self.situation, self.path)

    @staticmethod
    def _nearest(menu, share, all_in):
        """Which bet on the menu is closest to a real one? None if no bet is on the menu."""
        bets = [a for a in menu if a not in ("fold", "call", "check")]

        def distance(a):
            if a == "all-in":
                return 0.0 if all_in else abs(math.log(6.0 / max(share, 0.05)))
            return abs(math.log(a / max(share, 0.05)))
        return min(range(len(bets)), key=lambda i: distance(bets[i])) if bets else None

    def _step(self, kind, share, all_in):
        """Move one action down the tree."""
        menu = self._menu()
        if menu is None:
            self.lost = True
        elif kind in ("check", "call"):
            self.path += "k" if kind == "check" else "c"
        elif kind in ("bet", "raise"):
            size = self._nearest(menu, share, all_in)
            if size is None:
                self.lost = True
            else:
                self.path += str(size)

    def _chances(self, path, places):
        """(menu, [hand, action]) at a point of this round, or None if the table ends before it."""
        r = self.variant.rounds.index(self.street)
        menu = None if self.lost else self.blueprint.menu(r, self.situation, path)
        if not menu:
            return None
        if self._between[0] is not places:
            self._between = places, self.blueprint.between(places)
        return menu, self.blueprint.chances(r, self.situation, path, self._between[1])

    def likelihood(self, event, places):
        """How likely a balanced player is to take the action we saw, for each hand: once with the
        size it had, and once with any size. Call before `saw`. None if the table doesn't cover
        the situation."""
        self._enter(event.street)
        found = self._chances(self.path, places)
        if found is None:
            return None
        menu, chances = found
        if event.kind in ("bet", "raise"):
            size = self._nearest(menu, event.size, event.all_in)
            if size is None:
                return None
            bets = [i for i, a in enumerate(menu) if a not in ("fold", "call", "check")]
            # Real sizes fall between those of the table, so the other sizes count a little too.
            any_size = chances[:, bets].sum(axis=1)
            return 0.7 * chances[:, bets[size]] + 0.3 * any_size, any_size
        if event.kind not in menu:
            return None
        chance = chances[:, menu.index(event.kind)]
        return chance, chance

    def after_waiting(self, obs, places):
        """If we check or limp now: a balanced player's chance to bet, for each hand."""
        self._enter(obs.street)
        found = self._chances(self.path + ("c" if obs.to_call else "k"), places)
        if found is None or "check" not in found[0]:
            return None
        return 1.0 - found[1][:, found[0].index("check")]

    def after_bets(self, obs, places, targets):
        """If we bet or raise to one of `targets` now: a balanced player's chances to fold and call,
        [(fold, call) or None] in the same order. Several bets may lead to the same place in the table."""
        self._enter(obs.street)
        menu, answers = self._menu(), {None: None}
        sizes = [self._nearest(menu, (to - obs.opp_wager) / (obs.pot + obs.to_call), to >= obs.raise_max) if menu
                 else None for to in targets]
        for size in set(sizes) - {None}:
            found = self._chances(f"{self.path}{size}", places)
            answers[size] = found and "fold" in found[0] and (found[1][:, found[0].index("fold")],
                                                             found[1][:, found[0].index("call")]) or None
        return [answers[size] for size in sizes]

    def saw(self, event):
        """An action of the opponent (a reader.Seen)."""
        self._enter(event.street)
        self._step(event.kind, event.size, event.all_in)

    def acted(self, obs, action):
        if obs.street in self.variant.rounds:
            self._enter(obs.street)
            raised = action.kind == "raise"
            share = (action.value - obs.opp_wager) / (obs.pot + obs.to_call) if raised else 0.0
            self._step(action.kind, share, raised and action.value >= obs.raise_max)

    def policy(self, obs, place):
        """[(action, chance)] for our decision now, or None if the table can't help."""
        self._enter(obs.street)
        menu = self._menu()
        if menu is None or ("check" in menu) != (obs.to_call == 0):
            return None
        r = self.variant.rounds.index(obs.street)
        found = []
        for a, c in zip(menu, self.blueprint.chances(r, self.situation, self.path, self.blueprint.between(place))[0]):
            action = {"fold": FOLD, "call": CALL, "check": CHECK}.get(a)
            if action is None:
                if "raise" not in obs.kinds:
                    continue
                to = obs.raise_max if a == "all-in" else obs.opp_wager + int(a * (obs.pot + obs.to_call))
                action = raise_to(min(obs.raise_max, max(obs.raise_min, to)))
            found.append((action, float(c)))
        return found
