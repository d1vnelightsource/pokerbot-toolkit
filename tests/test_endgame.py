"""Folding a safe lead home."""
import random
from dataclasses import replace

import pytest

from arena import fast
from arena.roster import file_for
from bots.check_call import CheckCall
from tests.test_legalise import _random_move
from tests.test_strategy import spot
from toolkit.config import LIMITS
from toolkit.endgame import cost_of_giving_up, lead_is_safe
from toolkit.safe import SafeBot

BY_WINS = replace(LIMITS, ranking_by_wins=True)


@pytest.mark.parametrize("hands, big_first, cost", [
    (0, True, 0), (1, True, 20), (1, False, 10), (2, True, 30), (3, True, 50), (3, False, 40), (1000, False, 15000)])
def test_cost_is_the_blinds(hands, big_first, cost):
    assert cost_of_giving_up(LIMITS, hands, big_first) == cost


def test_the_lead_must_cover_everything_with_a_chip_to_spare():
    """Small blind now (10 in), then big, small, big: 10 + 20 + 10 + 20 = 60."""
    obs = replace(spot("pre-flop", pot=30, owed=10, mine=4990, theirs=4980, wager=10), hands_left=4)
    assert not lead_is_safe(replace(obs, bankroll=60), LIMITS)      # would end level, not ahead
    assert lead_is_safe(replace(obs, bankroll=61), LIMITS)
    # Chips already in the pot count as lost.
    deep = replace(obs, bankroll=300, my_stack=4700)
    assert not lead_is_safe(replace(deep, bankroll=350), LIMITS) and lead_is_safe(replace(deep, bankroll=351), LIMITS)


def play_out(stage, limits, hands_left, lead, rng):
    """Our wrapped caller against wild random play, from a given score. Returns the final score."""
    bot = SafeBot(CheckCall(stage.variant), stage.variant, stage.actions, limits)
    e, score, locked = stage.engine, lead, []
    moves = {c.__name__: c for c in e.DECODE_ACTION.values()}
    for i in range(hands_left):
        hand, s, me = 1001 - hands_left + i, stage.new_hand(), rng.randrange(2) if i == 0 else 1 - me
        while type(s).__name__ == "GameState":
            view = stage.view(s)
            if s.dealer % 2 == me:
                before = bot.stats["locked"]
                move = bot.get_move(stage.info(hand=hand, bankroll=score), view)
                locked.append(bot.stats["locked"] > before)
                move = moves[type(move).__name__](*move)
            else:
                move = _random_move(stage, s, view, rng)
            s = s.apply_action(move)
        score += s.payoffs[me]
    return score, locked


def test_a_safe_lead_is_never_lost(stage):
    """From just above the cost of giving up, against opponents who shove at random."""
    random.seed(5)
    rng = random.Random(6)
    variant = stage.variant
    try:
        for limits in (BY_WINS,):
            stage.variant = type(variant)(limits)
            for trial in range(60):
                hands = rng.randint(1, 40)
                lead = cost_of_giving_up(limits, hands, True) + cost_of_giving_up(limits, 1, True) + 1
                final, locked = play_out(stage, limits, hands, lead, rng)
                assert final > 0 and (not locked or all(locked))
    finally:
        stage.variant = variant


def test_the_lock_is_off_unless_asked_for(stage):
    random.seed(7)
    _, locked = play_out(stage, LIMITS, 20, 10**6, random.Random(8))
    assert locked and not any(locked)
    assert LIMITS.ranking_by_wins is False


def test_locked_bot_ends_ahead_in_a_real_match():
    """A whole match in the arena: once safe, always safe."""
    text = file_for("prelims", "pot_odds").read_text()
    assert "ranking_by_wins" not in text            # the frozen opponent predates the switch
    path = file_for("prelims", "bots.core:Core")
    changed = path.with_name("prelims_core_by_wins.py")
    changed.write_text(path.read_text().replace("ranking_by_wins: bool = False", "ranking_by_wins: bool = True"))
    result = fast.play_match("prelims", f"{changed}@MINIMAL", file_for("prelims", "caller"), "lock", keep_log=True)
    running, safe_since = 0, None
    for i, payoff in enumerate(result["payoffs"]):
        left = 1000 - i
        if safe_since is None and running > cost_of_giving_up(LIMITS, left, True) + 20:
            safe_since = i
        running += payoff
    assert safe_since is not None and running > 0
    assert min(result["payoffs"][safe_since + 1:]) >= -20       # from then on, blinds only
