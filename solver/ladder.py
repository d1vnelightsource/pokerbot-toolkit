"""Any community-card game, simplified to a ladder.

A hand is reduced to its place among all hands, cut into equal steps. When cards are dealt a
hand moves up or down the ladder with probabilities measured by dealing thousands of boards.
Bets come in a few sizes. The result keeps what matters for betting (position, pot size,
stack depth, who is ahead and how likely that is to change) and forgets the cards.

What it leaves out: the two players' moves are treated as independent, and a draw and a
made hand on the same step look alike.
"""
import numpy as np

from solver.cfr import Game
from toolkit.cards import FULL_DECK, card_bits
from toolkit.odds import OddsEngine
from toolkit.ranges import Range
from toolkit.start_data import START_DATA
from toolkit.start_table import StartTable


def steps_of(places, steps):
    return np.minimum((places * steps).astype(int), steps - 1)


def measure_moves(cards_shown, steps, boards, seed, hole=2, showdown=None, runouts=200, start_places=None):
    """How hands move between the steps from one betting round to the next.

    `cards_shown` is the number of board cards in each round, such as (0, 3, 4, 5).
    Returns one matrix of counts per gap between rounds.
    """
    rng = np.random.default_rng(seed)
    odds = OddsEngine(showdown, StartTable.unpack(START_DATA) if hole == 2 else None, seed)
    odds.prepare_start(hole, cards_shown[-1], stored=start_places)
    counts = [np.zeros((steps, steps)) for _ in cards_shown[1:]]
    deck = card_bits(FULL_DECK)
    for _ in range(boards):
        cards = deck[rng.permutation(52)[:cards_shown[-1]]]
        hands = Range.start(hole, FULL_DECK & ~int(cards.sum()), rng=rng).hands     # all, or a sample if too many
        before = None
        for r, n in enumerate(cards_shown):
            board = int(cards[:n].sum())
            now = steps_of(odds.strengths(hands, board, cards_shown[-1], runouts=runouts, max_s=60.0), steps)
            if before is not None:
                np.add.at(counts[r - 1], (before, now), 1.0)
            before = now
    return counts


def moves_from(counts):
    """Counts to probabilities, smoothed a little so that no move is impossible."""
    counts = counts + 1e-4 * counts.sum() / counts.size
    return counts / counts.sum(axis=1, keepdims=True)


# Bets considered. Deep in a raising war there is only one size, and then all-in.
FIRST_ROUND = ([("pot", 1.0)], [("pot", 1.0)], [("pot", 1.0)], [("all-in", 0)])
LATER_ROUNDS = ([("pot", 0.5), ("pot", 1.0), ("pot", 2.0)], [("pot", 1.0)], [("all-in", 0)])


def menu_from(text):
    """Bet sizes from text such as "0.5,1,2/1/all": three sizes for the first bet, one for a raise, then
    only all-in. Sizes are shares of the pot."""
    return tuple([("all-in", 0) if x == "all" else ("pot", float(x)) for x in level.split(",")] for level in text.split("/"))


def ladder_game(moves, stack=5000, blinds=(10, 20), first=FIRST_ROUND, later=LATER_ROUNDS):
    """`moves` holds one probability matrix per gap between betting rounds."""
    def bet_menu(r, raises):
        menu = first if r == 0 else later
        return list(menu[raises]) if raises < len(menu) else []

    steps, rounds = len(moves[0]), len(moves) + 1
    better = np.sign(np.arange(steps)[:, None] - np.arange(steps)[None, :]).astype(float)
    even = np.full(steps, 1.0 / steps)
    return Game(states=steps, posts=blinds, stack=stack, first=(0,) + (1,) * (rounds - 1), sizes=bet_menu,
                start=(even, even), joint=np.ones((steps, steps)), showdown=lambda e: better,
                events=tuple(((1.0, m),) for m in moves))
