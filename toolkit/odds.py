"""Equity (win chance plus half the ties) against a weighted range.

Picks the method by itself:
  table    before the board, if a table for this game is loaded
  exact    every opponent hand on every possible board, when that fits the time
  sampled  random hands and boards otherwise, with an honest error estimate
Work is done in batches of about 0.2 ms or less, checking the clock between them.
"""
import time
from dataclasses import dataclass
from math import comb, sqrt

import numpy as np

from toolkit.cards import FULL_DECK, all_subsets, card_bits
from toolkit.evaluator import Showdown
from toolkit.ranges import Range
from toolkit.start_matrix import StartMatrix
from toolkit.start_places import StartPlaces
from toolkit.start_table import StartTable


@dataclass(frozen=True)
class Equity:
    value: float
    error: float        # half-width of the 95% interval; 0 when exact
    method: str
    trials: int


UNKNOWN = Equity(0.5, 0.5, "none", 0)


class OddsEngine:
    BATCH = 8192
    MAX_START_HANDS = 25000     # three-card hands (22,100) still fit

    def __init__(self, showdown=None, table=None, seed=None, now=time.perf_counter):
        self.showdown = showdown or Showdown()
        self.table = table
        self.rng = np.random.default_rng(seed)
        self.now = now
        self.speed = 2e7        # hand comparisons per second; corrected as we go
        self._start = {}        # (hole cards, board size) -> function: hands -> their places
        self._crowds = {}       # number of cards -> some hands of that size, for `rough`
        self._warm_up()

    def _warm_up(self):
        """Learn this machine's speed. Called while loading, before the match clock runs."""
        hole = 2 if self.showdown.use_hole is None else self.showdown.use_hole + 2
        mine, board = (1 << hole) - 1, 0b1111 << 30         # any valid turn spot will do
        live = FULL_DECK & ~(mine | board)
        hands = all_subsets(live & 0xFFFFF, hole)[:300]
        weights = np.full(len(hands), 1.0 / len(hands))
        for _ in range(3):
            self._exact(mine, board, hands, weights, 1, live, 1.0)

    def equity(self, mine, board, opp, board_size, dead=0, my_total=None,
               max_s=0.004, target=0.005, budget=None):
        """My equity, given card sets for my hand, the board and any other dead cards.

        `opp` is a Range. `my_total` is my final hand size if I still get cards.
        Stops after `max_s` seconds or when the error is below `target`. A decision's
        `budget` sets both, so the work shrinks by itself as the match clock runs down.
        """
        mine, board, dead = int(mine), int(board), int(dead)
        known = mine | board | dead
        opp = opp.without(known)
        if len(opp) == 0:
            return UNKNOWN
        to_come = board_size - board.bit_count()
        my_missing = (my_total or mine.bit_count()) - mine.bit_count()
        if budget is not None:
            max_s, target = min(budget.effort.max_s, budget.left()), budget.effort.target

        # Cards every opponent hand contains can't come on the board either.
        shared = int(np.bitwise_and.reduce(opp.hands))
        # The table averages over suits, so it is only right if no card is singled out.
        if (dead == shared == my_missing == 0 and self.table_fits(mine, board, board_size)
                and int(opp.hands[0]).bit_count() == self.table.HOLE):
            return Equity(self.table.lookup(mine, opp), self.table.ERROR, "table", 0)

        live = FULL_DECK & ~known & ~shared
        if my_missing == 0 and opp.complete:
            work = len(opp) * comb(live.bit_count(), to_come) * self._parts_per_hand(opp.hands, board_size)
            if work <= self.speed * max_s * 0.7:
                return self._exact(mine, board, opp.hands, opp.weights, to_come, live, max_s)
        return self._sampled(mine, board, opp, to_come, my_missing, live, max_s, target)

    def table_fits(self, mine, board, board_size):
        """Do we have stored equities for this kind of hand, before the board?"""
        t = self.table
        return (t is not None and self.showdown.use_hole is None and board == 0
                and (mine.bit_count(), board_size) == (t.HOLE, t.BOARD))

    def _parts_per_hand(self, hands, board_size):
        return self.showdown.work(int(hands[0]).bit_count(), board_size)

    def _boards_at_once(self, hands, board_size):
        """How many boards to score between two looks at the clock. Scoring many boards in one go is
        much cheaper per board (see evaluate_all). If each hand has several parts, they are looked up
        and not scored, so all that counts is how many there are in total (at most 1,326 pairs)."""
        work = len(hands)
        if self.showdown.use_hole is not None:
            work = len(hands) // 2 + 330 * comb(board_size, 5 - self.showdown.use_hole)
        return max(1, 6 * self.BATCH // work)

    def _exact(self, mine, board, hands, weights, to_come, live, max_s):
        started = self.now()
        sd = self.showdown
        boards = all_subsets(live, to_come)
        # Random order, so that a run cut short is still a fair sample of boards.
        boards = boards[self.rng.permutation(len(boards))]
        my_parts = sd.hole_parts(np.array([mine], dtype=np.int64))
        board_size = board.bit_count() + to_come
        parts, per_batch = self._parts_per_hand(hands, board_size), self._boards_at_once(hands, board_size)
        won, seen, done = [], [], 0
        for i in range(0, len(boards), per_batch):
            if done and self.now() - started > max_s:
                break
            extra = boards[i:i + per_batch]
            me = sd.score(my_parts, sd.board_parts(extra | board))
            them = sd.table(hands, extra | board)
            possible = (hands[None, :] & extra[:, None]) == 0
            me = me[:, None]
            result = ((them < me) + 0.5 * (them == me)) * possible
            won.append(result @ weights)
            seen.append(possible @ weights)
            done += len(extra)
        count = len(hands) * done
        self._learn_speed(count * parts, self.now() - started)
        won, seen = np.concatenate(won), np.concatenate(seen)
        if seen.sum() <= 0:
            return UNKNOWN
        value = float(won.sum() / seen.sum())
        if done == len(boards):
            return Equity(value, 0.0, "exact", count)
        spread = float(((won - value * seen) ** 2).sum())
        error = 1.96 * sqrt(spread) / float(seen.sum()) + 3.0 / count
        return Equity(value, min(error, 0.5), "sampled", count)

    def _learn_speed(self, work, seconds):
        if seconds > 0 and work >= 1000:
            # Move faster towards bad news: overrunning costs more than undershooting.
            rate = work / seconds
            self.speed += (rate - self.speed) * (0.5 if rate < self.speed else 0.1)

    def _sampled(self, mine, board, opp, to_come, my_missing, live, max_s, target):
        end = self.now() + max_s
        sd, rng = self.showdown, self.rng
        bits = card_bits(live)
        ladder = np.cumsum(opp.weights)
        ladder[-1] = 1.0
        parts = self._parts_per_hand(opp.hands, board.bit_count() + to_come)
        # Small batches cost almost as much as medium ones, so never go below 512 for simple games.
        size = int(min(max(self.speed * max_s / (8 * parts), 128, 512 // parts), self.BATCH / (2 * parts) + 64))
        mine_fixed = np.array([mine], dtype=np.int64)
        n, total, squares = 0, 0.0, 0.0
        while True:
            # Evenly spaced draws from the range, which are steadier than independent ones.
            pick = np.searchsorted(ladder, (np.arange(size) + rng.random()) / size, side="right")
            theirs = opp.hands[np.minimum(pick, len(opp) - 1)]
            taken, extra, mine_extra = theirs.copy(), np.zeros(size, np.int64), np.zeros(size, np.int64)
            fine = np.ones(size, dtype=bool)
            for j in range(to_come + my_missing):
                card = bits[rng.integers(0, len(bits), size)]
                fine &= (taken & card) == 0
                taken |= card
                if j < to_come:
                    extra |= card
                else:
                    mine_extra |= card
            # Draws that used a card twice are thrown away. Each opponent hand is
            # equally likely to lose draws this way, so the result stays unbiased.
            theirs, extra, mine_extra = theirs[fine], extra[fine], mine_extra[fine]
            if len(theirs):
                full = sd.board_parts(extra | board)
                me = sd.score(sd.hole_parts(mine_extra | mine if my_missing else mine_fixed), full)
                them = sd.score(sd.hole_parts(theirs), full)
                result = (them < me) + 0.5 * (them == me)
                n += len(result)
                total += float(result.sum())
                squares += float((result * result).sum())
            if n:
                mean = total / n
                variance = max(0.0, squares / n - mean * mean)
                # 3/n covers the case where every sample came out the same.
                error = max(1.96 * sqrt(variance / n), 3.0 / n)
                if error <= target or self.now() >= end:
                    return Equity(mean, min(error, 0.5), "sampled", n)
            elif self.now() >= end:
                return UNKNOWN

    def strengths(self, hands, board, board_size, known=0, among=None, runouts=16, max_s=0.004):
        """How good each hand is: its place among all hands, from 0 (worst) to 1 (best),
        spread evenly whatever the street.

        Hands are ordered by the share of other hands they beat, averaged over random
        ways to finish the board. That is what the opponent can judge without seeing
        our cards. With `runouts=0` hands are compared as they stand now, which is quick
        but blind to draws.

        `among` lists the hands to compare with; by default `hands` itself.
        Once the opponent has shown a card, `hands` shrinks but `among` must not: a pair
        of aces is still a great hand even if we know they hold an ace.
        """
        board, known = int(board), int(known)
        among = hands if among is None else among
        if len(hands) == 0 or len(among) == 0:
            return np.full(len(hands), 0.5)
        if board == 0:
            stored = self._stored_places(hands, board_size)
            if stored is not None:
                return stored
        sd = self.showdown
        same = len(hands) == len(among) and (hands is among or bool((hands == among).all()))
        everyone = among if same else np.concatenate([among, hands])
        crowd = slice(0, len(among))
        wanted = crowd if same else slice(len(among), None)
        to_come = board_size - board.bit_count()
        if to_come == 0 or (runouts == 0 and board.bit_count() >= 5 - (sd.use_hole or 5)):
            score = sd.table(everyone, np.array([board], dtype=np.int64))[0]
            return _places(score[wanted], score[crowd])

        shared = int(np.bitwise_and.reduce(hands))
        extras = spread_runouts(self.rng, card_bits(FULL_DECK & ~(known | board | shared)), to_come,
                                 max(1, runouts))
        beaten, counted = np.zeros(len(everyone)), np.zeros(len(everyone))
        group = self._boards_at_once(everyone, board_size)
        end = self.now() + max_s
        for i in range(0, len(extras), group):
            if i and self.now() >= end:
                break
            extra = extras[i:i + group]
            possible = (everyone[None, :] & extra[:, None]) == 0
            scores = sd.table(everyone, extra | board)
            for score, ok in zip(scores, possible):
                others = score[crowd][ok[crowd]]
                if len(others):
                    beaten += _places(score, others) * ok
                    counted += ok
        average = np.where(counted, beaten / np.maximum(counted, 1), 0.5)
        # The average bunches in the middle while cards are still to come (from about
        # 0.2 to 0.8 on the flop), so turn it into a place.
        return _places(average[wanted], average[crowd])

    def against_each(self, mine, board, hands, board_size, runouts=48, max_s=0.004):
        """Our chance to win against each single opponent hand (ties count half).

        With it, our chances against any part of their range are one multiplication away:
        the hands that would call a bet, those that would raise, and so on. All hands are
        judged on the same runouts, so comparisons between them are steadier than the
        overall level; the caller can correct the level with `equity`.
        """
        mine, board = int(mine), int(board)
        if self.table_fits(mine, board, board_size) and int(hands[0]).bit_count() == self.table.HOLE:
            return self.table.against_each(mine, hands)
        sd = self.showdown
        my_parts = sd.hole_parts(np.array([mine], dtype=np.int64))
        to_come = board_size - board.bit_count()
        live = card_bits(FULL_DECK & ~(mine | board | int(np.bitwise_and.reduce(hands))))
        if to_come == 0:
            extras = np.zeros(1, dtype=np.int64)
        elif to_come == 1 and runouts >= len(live):
            extras = live                       # every possible last card: exact
        else:
            extras = spread_runouts(self.rng, live, to_come, max(1, runouts))
        won, counted = np.zeros(len(hands)), np.zeros(len(hands))
        group = self._boards_at_once(hands, board_size)
        end = self.now() + max_s
        for i in range(0, len(extras), group):
            if i and self.now() >= end:
                break
            extra = extras[i:i + group]
            me = sd.score(my_parts, sd.board_parts(extra | board))[:, None]
            them = sd.table(hands, extra | board)
            possible = (hands[None, :] & extra[:, None]) == 0
            won += (((them < me) + 0.5 * (them == me)) * possible).sum(axis=0)
            counted += possible.sum(axis=0)
        return np.where(counted, won / np.maximum(counted, 1), 0.5)

    def rough(self, mine, board, shown, hole, board_size, crowd=400):
        """Quick and rough: the share of the hands they may hold that we beat as things stand now.
        Blind to draws and to everything they did. `shown`: cards of theirs we have seen."""
        if board == 0:
            stored = self._stored_places(np.array([mine], dtype=np.int64), board_size)
            return 0.5 if stored is None else float(stored[0])
        missing = hole - shown.bit_count()
        if missing not in self._crowds:
            every = all_subsets(FULL_DECK, missing) if comb(52, missing) <= self.MAX_START_HANDS else \
                Range.start(missing, FULL_DECK, rng=self.rng).hands
            self._crowds[missing] = every[self.rng.permutation(len(every))[:crowd]]
        theirs = self._crowds[missing]
        theirs = theirs[(theirs & (mine | board | shown)) == 0] | shown
        if not len(theirs):
            return 0.5
        sd, here = self.showdown, self.showdown.board_parts(np.array([board], dtype=np.int64))
        me, them = (sd.score(sd.hole_parts(h), here) for h in (np.array([mine], dtype=np.int64), theirs))
        return float(((them < me) + 0.5 * (them == me)).mean())

    def _stored_places(self, hands, board_size):
        """Places before the board, if we have a table or learned them while loading."""
        hole = int(hands[0]).bit_count()
        t = self.table
        if t is not None and self.showdown.use_hole is None and (hole, board_size) == (t.HOLE, t.BOARD):
            return t.places(hands)
        known = self._start.get((hole, board_size))
        return known(hands) if known else None

    def prepare_start(self, hole, board_size, max_s=1.0, stored=None):
        """Learn the places of all starting hands. Call while loading, before the clock runs.

        For games without a table of two-card hands. A few runouts during play would be far too
        noisy before the board (off by more than 10% of all hands). `stored`: places worked out
        beforehand (toolkit/start_places.py), the only way with four or more private cards.
        """
        if stored and stored[0] == hole:
            self._start[hole, board_size] = StartPlaces.unpack(stored).places
        elif board_size and comb(52, hole) <= self.MAX_START_HANDS:
            hands = np.sort(all_subsets(FULL_DECK, hole))
            if self._stored_places(hands[:1], board_size) is None:
                places = self.strengths(hands, 0, board_size, runouts=3000, max_s=max_s)
                self._start[hole, board_size] = lambda some: places[np.searchsorted(hands, some)]


def showdown_for(variant):
    """How hands are compared in this game."""
    return variant.showdown() if variant.showdown else Showdown(variant.use_hole)


def odds_for(variant, seed=None, now=time.perf_counter):
    """The engine for one game: its way to compare hands, and its table of starting hands."""
    table = StartMatrix.unpack(variant.start_chances) if variant.start_chances else \
        StartTable.unpack(variant.start_data) if variant.start_data else None
    return OddsEngine(showdown_for(variant), table, seed, now)


def spread_runouts(rng, live, size, count):
    """`count` random runouts dealt off shuffled decks, so cards repeat as rarely as
    possible. About a third less error than independent runouts for the same work."""
    per_deck = len(live) // size
    decks = [rng.permutation(live)[:per_deck * size].reshape(per_deck, size).sum(axis=1)
             for _ in range(-(-count // per_deck))]
    return np.concatenate(decks)[:count]


def _places(values, among):
    """Each value's place among others, 0 to 1. Equal values share the middle place."""
    ordered = np.sort(among)
    return (np.searchsorted(ordered, values, "left")
            + np.searchsorted(ordered, values, "right")) / (2 * len(ordered))
