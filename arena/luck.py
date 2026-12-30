"""Takes the luck of the deal out of results, so that fewer matches give the same certainty.

Each time community cards are dealt, luck moves chips from one player to the other: the pot
at that moment times the change in the chance to win it. The arena knows both hands, so it can
compute this. Over many deals that luck is zero on average whatever the bots do, because the
chance before the deal IS the average of the chances after it. So a result minus its luck has
exactly the same true mean as the result itself, and much less noise.

(A simple form of what poker research calls AIVAT.) It only corrects chips per hand. Matches won
are always counted as they were really played.
"""
from math import comb

import numpy as np

from toolkit.cards import FULL_DECK, all_subsets, card_bits, to_mask
from toolkit.evaluator import Showdown

SAMPLE = 400        # boards used when there are too many to try them all


def chance(hands, board, board_size, showdown, rng):
    """The first hand's chance to beat the second (ties count half), both being known."""
    live = FULL_DECK & ~(hands[0] | hands[1] | board)
    missing = board_size - board.bit_count()
    if comb(live.bit_count(), missing) <= (1500 if showdown.use_hole is None else SAMPLE):
        runouts = all_subsets(live, missing)
    else:                       # an unbiased estimate keeps the correction unbiased
        order = rng.random((SAMPLE, live.bit_count())).argpartition(missing, axis=1)[:, :missing]
        runouts = np.bitwise_or.reduce(card_bits(live)[order], axis=1)
    boards = showdown.board_parts(runouts | board)
    first, second = (showdown.score(showdown.hole_parts(np.array([h], dtype=np.int64)), boards) for h in hands)
    return float(((first > second) + 0.5 * (first == second)).mean())


def luck_of_deals(hands, deals, board_size, rng, showdown=Showdown()):
    """Chips the first player owes to luck. `deals`: (board before, board after, pot) per deal."""
    total = 0.0
    for before, after, pot in deals:
        total += pot * (chance(hands, after, board_size, showdown, rng) - chance(hands, before, board_size, showdown, rng))
    return total


def luck_of_hand(end, stack, rng, board_size=5, showdown=Showdown()):
    """The same for a finished hand of the organisers' engine, from the view of seat 0.

    Works for any engine whose states have `hands`, `chips` and, if there is a board, a `deck`
    with `peek(street)`. Cards that players exchange by choice are skill, not luck, so a deal
    is only counted while both hands stay as they are.
    """
    states, state = [], end.parent_state
    while state is not None:
        states.append(state)
        state = state.parent_state
    if not hasattr(states[0], "deck"):
        return 0.0
    deals, known = [], 0
    for state in reversed(states):
        board = to_mask([str(c) for c in state.deck.peek(state.street)]) if state.street else 0
        if board != known:
            deals.append((known, board, 2 * stack - sum(state.chips)))
            known = board
    hands = [to_mask([str(c) for c in h]) for h in states[0].hands]
    return luck_of_deals(hands, deals, board_size, rng, showdown) if deals else 0.0
