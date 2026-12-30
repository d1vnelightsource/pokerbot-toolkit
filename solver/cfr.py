"""Counterfactual regret minimisation for two-player betting games, offline.

The solver plays the game against itself many times. After each round of play it looks at
every decision and asks how much better each action would have done (the regret), then
plays regretted actions more often. The average of all strategies played approaches a
balanced one that no opponent can exploit within the simplified game.

A game here is: rounds of betting; a private state per player (a card, or the strength
tenth of a hand); and public events between rounds that move the private states. All
betting histories are worked through at once as arrays, so a solve takes minutes.
"""
from dataclasses import dataclass, field

import numpy as np

FOLD, CALL, CHECK = "fold", "call", "check"


@dataclass(frozen=True)
class Game:
    states: int                 # private states per player
    posts: tuple                # chips put in before the first round, by player 0 and 1
    stack: float
    first: tuple                # who acts first in each round
    sizes: object               # sizes(round, raises so far) -> list of bets, see `_target`
    start: tuple                # initial weight of each private state, one array per player
    joint: np.ndarray           # joint[i, j]: weight of player 0 in state i with player 1 in state j
    showdown: object            # showdown(event) -> matrix: player 0's result per chip at stake
    events: tuple               # between rounds: ((probability, matrix), ...), one tuple per gap


@dataclass
class History:
    """All ways the game can have gone up to the start of a round, as parallel arrays.

    Players remember all of it. Letting them forget (for instance keeping only the size of the
    pot) makes the table smaller, but then the solution gets worse with more steps, not better.
    """
    paid: np.ndarray            # chips in from each player (equal at the start of a round, but for blinds)
    event: np.ndarray           # last public event
    text: list                  # the betting so far, such as "0c kk k1c": one word per round


class Node:
    """One decision within a round, for all histories at once."""

    def __init__(self, player, paid, actions, raises):
        self.player, self.paid, self.actions, self.raises = player, paid, actions, raises
        self.legal = None       # [history, action]
        self.children = []


class Solver:
    def __init__(self, game):
        self.game = game
        posts = np.array([game.posts], dtype=float)
        history = History(posts, np.array([0]), [""])
        self.rounds = []                    # per round: dict(root, leaves, situation index, ...)
        for r in range(len(game.first)):
            history = self._build_round(r, history)
        self.steps = 0

    # --- the tree -----------------------------------------------------------------------------
    def _build_round(self, r, history):
        g, info = self.game, {"nodes": [], "leaves": []}
        info["names"], info["event"] = history.text, history.event
        info["root"] = self._grow(r, g.first[r], history.paid[:, 0], history.paid[:, 1], 0, False, info)
        self.rounds.append(info)
        # Histories that reach the next round: every way this one can end without a fold.
        # If the money is all in and only one public event can follow, there is nothing left
        # to decide, so the showdown is worked out directly.
        ends, last = info["leaves"], r == len(g.first) - 1
        info["runout"] = None if last or any(len(e) > 1 for e in g.events[r:]) else self._runout(r)
        paid, event, text = [], [], []
        count = 0 if last else len(g.events[r])
        for n, leaf in enumerate(ends):
            over = leaf["paid"] >= g.stack if info["runout"] is not None else np.zeros(len(leaf["paid"]), bool)
            leaf["on"], leaf["over"] = np.flatnonzero(~over), np.flatnonzero(over)
            for e in range(count):
                paid.append(np.stack([leaf["paid"], leaf["paid"]], axis=1)[leaf["on"]])
                event.append(np.full(len(leaf["on"]), e))
                mark = f"/{e}" if count > 1 else ""
                text += [f"{history.text[i]} {leaf['path']}{mark}".strip() for i in leaf["on"]]
        return None if last else History(np.concatenate(paid), np.concatenate(event), text)

    def _runout(self, r):
        """Result per chip at stake if both simply wait for the last card from here on."""
        moves = np.eye(self.game.states)
        for ((chance, move),) in self.game.events[r:]:
            moves = moves @ (chance * move)
        return (moves @ self.game.showdown(0) @ moves.T) * self.game.joint

    def _target(self, bet, matched):
        """New total of the player who bets, when both would have `matched` chips in after a call."""
        kind, amount = bet
        extra = {"pot": 2 * matched * amount if kind == "pot" else 0, "chips": amount, "all-in": np.inf}[kind]
        return np.minimum(matched + extra, self.game.stack)

    def _grow(self, r, player, paid0, paid1, raises, acted, info, path=""):
        paid = [paid0, paid1]
        own, other = paid[player], paid[1 - player]
        facing = bool((other > own).any())
        actions = [FOLD, CALL] if facing else [CHECK]
        bets = self.game.sizes(r, raises)
        node = Node(player, (paid0, paid1), actions + bets, raises)
        node.id, node.path = len(info["nodes"]), path       # path: k check, c call, 0 1 2 bet sizes
        info["nodes"].append(node)
        shape = (len(info["names"]), self.game.states, len(node.actions))
        node.regret, node.total = np.zeros(shape), np.zeros(shape)
        legal = np.ones((len(own), len(node.actions)), dtype=bool)
        for a, action in enumerate(node.actions):
            if action == FOLD:
                node.children.append({"fold": player, "lost": own})
            elif action == CALL:
                # A limp leaves the big blind the option to raise; any other call ends the round.
                if r == 0 and raises == 0 and not acted:
                    level = [other, other]
                    node.children.append(self._grow(r, 1 - player, *level, raises, True, info, path + "c"))
                else:
                    node.children.append(self._leaf(info, other, path + "c"))
            elif action == CHECK:
                if acted:
                    node.children.append(self._leaf(info, own, path + "k"))
                else:
                    node.children.append(self._grow(r, 1 - player, paid0, paid1, raises, True, info, path + "k"))
            else:
                to = self._target(action, other)
                legal[:, a] = to > other
                level = [paid0, paid1]
                level[player] = to
                size = str(a - (2 if facing else 1))
                node.children.append(self._grow(r, 1 - player, *level, raises + 1, True, info, path + size))
        node.legal = legal
        return node

    @staticmethod
    def _leaf(info, paid, path):
        leaf = {"paid": paid, "path": path, "number": len(info["leaves"])}
        info["leaves"].append(leaf)
        return leaf

    # --- playing it through ------------------------------------------------------------------
    @staticmethod
    def _match(regret):
        """Play each action in proportion to its positive regret."""
        good = np.maximum(regret, 0.0)
        total = good.sum(axis=2, keepdims=True)
        return np.where(total > 0, good / np.where(total > 0, total, 1.0), 1.0 / regret.shape[2])

    def _strategy(self, node, info, average=False):
        if average:
            total = node.total.sum(axis=2, keepdims=True)
            table = np.where(total > 0, node.total / np.where(total > 0, total, 1.0), 1.0 / node.total.shape[2])
        else:
            table = self._match(node.regret)
        play = table * node.legal[:, None, :]
        total = play.sum(axis=2, keepdims=True)
        return np.where(total > 0, play / np.where(total > 0, total, 1.0),
                        node.legal[:, None, :] / node.legal.sum(axis=1)[:, None, None])

    def _walk(self, r, reach, learn, best_for=None, average=False):
        """Values of both players at the start of round r, for each history and private state."""
        info, g = self.rounds[r], self.game
        info["ends"] = [None] * len(info["leaves"])
        self._forward(info["root"], reach, info, best_for, average)
        # Everything that comes after this round, for all its endings together.
        if r == len(g.first) - 1:
            after = []
            for leaf, (a, b) in zip(info["leaves"], info["ends"]):
                va, vb = np.empty_like(a), np.empty_like(b)
                for e in np.unique(info["event"]):
                    at = info["event"] == e
                    result = g.showdown(e) * g.joint
                    va[at] = b[at] @ result.T
                    vb[at] = -(a[at] @ result)
                after.append((va * leaf["paid"][:, None], vb * leaf["paid"][:, None]))
        else:
            nexts = [[], []]
            for leaf, (a, b) in zip(info["leaves"], info["ends"]):
                for _, move in g.events[r]:
                    nexts[0].append(a[leaf["on"]] @ move)
                    nexts[1].append(b[leaf["on"]] @ move)
            va, vb = self._walk(r + 1, (np.concatenate(nexts[0]), np.concatenate(nexts[1])), learn, best_for, average)
            after, at = [], 0
            for leaf, (a, b) in zip(info["leaves"], info["ends"]):
                total, on, over = (np.zeros_like(a), np.zeros_like(b)), leaf["on"], leaf["over"]
                for chance, move in g.events[r]:
                    total[0][on] += chance * (va[at:at + len(on)] @ move.T)
                    total[1][on] += chance * (vb[at:at + len(on)] @ move.T)
                    at += len(on)
                if len(over):
                    total[0][over] = g.stack * (b[over] @ info["runout"].T)
                    total[1][over] = -g.stack * (a[over] @ info["runout"])
                after.append(total)
        return self._backward(info["root"], reach, info, after, learn, best_for, average)

    def _forward(self, node, reach, info, best_for, average):
        node.play = self._strategy(node, info, average)
        for a, child in enumerate(node.children):
            if isinstance(child, dict) and "fold" in child:
                continue
            to = list(reach)
            if best_for is None or node.player != best_for:
                to[node.player] = reach[node.player] * node.play[:, :, a]
            if isinstance(child, Node):
                self._forward(child, tuple(to), info, best_for, average)
            else:
                info["ends"][child["number"]] = tuple(to)

    def _backward(self, node, reach, info, after, learn, best_for, average):
        g, p = self.game, node.player
        mine, theirs = [], []
        for a, child in enumerate(node.children):
            to = list(reach)
            if best_for is None or p != best_for:
                to[p] = reach[p] * node.play[:, :, a]
            if isinstance(child, dict) and "fold" in child:
                lost = child["lost"][:, None]
                against = to[1 - p] @ (g.joint.T if p == 0 else g.joint)
                own = to[p] @ (g.joint if p == 0 else g.joint.T)
                values = [None, None]
                values[p], values[1 - p] = -lost * against, lost * own
            elif isinstance(child, Node):
                values = self._backward(child, tuple(to), info, after, learn, best_for, average)
            else:
                values = after[child["number"]]
            mine.append(values[p])
            theirs.append(values[1 - p])
        mine = np.stack(mine, axis=2)
        out = [None, None]
        if best_for == p:
            out[p] = np.where(node.legal[:, None, :], mine, -np.inf).max(axis=2)
        else:
            out[p] = (mine * node.play).sum(axis=2)
        out[1 - p] = sum(theirs)
        if learn:
            node.regret += np.where(node.legal[:, None, :], mine - out[p][:, :, None], 0.0)
            np.maximum(node.regret, 0.0, out=node.regret)
            node.total += learn * reach[p][:, :, None] * node.play
        return out

    def _start(self):
        return tuple(np.asarray(s, dtype=float)[None, :] for s in self.game.start)

    def run(self, steps):
        """More rounds of self-play. Later ones count more in the average."""
        for _ in range(steps):
            self.steps += 1
            self._walk(0, self._start(), learn=self.steps)
        return self

    # --- answers -------------------------------------------------------------------------------
    def value(self):
        """Chips player 0 expects when both play the average strategy."""
        va, _ = self._walk(0, self._start(), learn=0, average=True)
        return float((va * self._start()[0]).sum())

    def exploitability(self):
        """Chips per hand the best possible opponent wins on average against the average strategy."""
        total = 0.0
        for p in (0, 1):
            values = self._walk(0, self._start(), learn=0, best_for=p, average=True)
            total += float((values[p] * self._start()[p]).sum())
        return total / 2

    def how_often(self):
        """For each round, the chance that each situation comes up when both play the average strategy."""
        self._walk(0, self._start(), learn=0, average=True)
        found = [np.ones(1)]
        for r in range(len(self.rounds) - 1):
            total = []
            for leaf, (a, b) in zip(self.rounds[r]["leaves"], self.rounds[r]["ends"]):
                total += [a[leaf["on"]].sum(axis=1) * b[leaf["on"]].sum(axis=1)] * len(self.game.events[r])
            found.append(np.concatenate(total))
        return found

    def round_values(self):
        """What each hand is worth when a round of betting has just ended, before the next cards
        are dealt, with both playing the average strategy. A list of (the round to come, player,
        stack left per chip in the pot, equity if all cards came without betting, expected share
        of the pot, how often this happens).

        "Before the deal" matters. A hand of 50% now may be 20% or 80% after the flop, and strong
        hands gain more from betting than weak ones lose, so the average of the values after the
        deal is well above the value of a hand that is still 50% then.
        """
        rows, g = [], self.game
        reached = {}
        walk = Solver._walk

        def record(r, reach, *args, **kwargs):
            out = walk(self, r, reach, *args, **kwargs)
            reached[r] = reach, out
            return out
        self._walk = record
        try:
            self._walk(0, self._start(), learn=0, average=True)
        finally:
            del self._walk
        for r in range(1, len(self.rounds)):
            reach, values = reached[r]
            paid = self.rounds[r]["root"].paid[0][:, None]
            result = self._runout(r) if r < len(self.rounds) - 1 else g.showdown(0) * g.joint
            for p in (0, 1):
                theirs = reach[1 - p]
                mass = theirs.sum(axis=1, keepdims=True)
                there = mass[:, 0] > 1e-6
                equity = (theirs @ (result.T if p == 0 else -result) / np.maximum(mass, 1e-12) + 1) / 2
                share = (values[p] / np.maximum(mass, 1e-12) + paid) / (2 * paid)
                depth = (g.stack - paid[:, 0]) / (2 * paid[:, 0])
                at = 0
                for leaf, ends in zip(self.rounds[r - 1]["leaves"], self.rounds[r - 1]["ends"]):
                    n, own = len(leaf["on"]), ends[p][leaf["on"]]
                    before = np.zeros((2, n, g.states))
                    for chance, move in g.events[r - 1]:
                        here = slice(at, at + n)
                        before += chance * np.stack([equity[here] @ move.T, share[here] @ move.T])
                        at += n
                    for h in range(n):
                        if there[here][h]:
                            rows += [(r, p, depth[here][h], *x) for x in zip(*before[:, h], own[h] * mass[here][h, 0])]
        return np.array(rows)

    def average(self, r, node):
        total = node.total.sum(axis=2, keepdims=True)
        return np.where(total > 0, node.total / np.where(total > 0, total, 1.0), 1.0 / node.total.shape[2])


# --- two small games with known answers, to check the solver -----------------------------------

def kuhn():
    """Three cards, one card each, one bet of 1. Known value for the first player: -1/18."""
    joint = (1 - np.eye(3)) / 6
    order = np.sign(np.arange(3)[:, None] - np.arange(3)[None, :]).astype(float)
    return Game(states=3, posts=(1, 1), stack=2, first=(0,), sizes=lambda r, n: [("chips", 1)] if n == 0 else [],
                start=(np.ones(3), np.ones(3)), joint=joint, showdown=lambda e: order, events=())


def leduc():
    """Six cards, two rounds, one shared card, bets of 2 then 4, at most two bets a round.
    Known value for the first player: about -0.0856."""
    rank = np.arange(6) // 2
    joint = (1 - np.eye(6)) / 30

    def showdown(shared):
        power = np.where(rank == rank[shared], 10, rank)
        return np.sign(power[:, None] - power[None, :]).astype(float)

    events = (tuple((0.25, np.diag((np.arange(6) != c).astype(float))) for c in range(6)),)
    return Game(states=6, posts=(1, 1), stack=100, first=(0, 0),
                sizes=lambda r, n: [("chips", 2 if r == 0 else 4)] if n < 2 else [],
                start=(np.ones(6), np.ones(6)), joint=joint, showdown=showdown, events=events)
