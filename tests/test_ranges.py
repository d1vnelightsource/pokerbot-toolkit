"""Ranges, Bayesian updates and reading the opponent's actions."""
import random
import time
from dataclasses import replace

import numpy as np
import pytest

from bots.pot_odds import PotOdds
from tests.test_legalise import _random_move
from toolkit.actions import Action, raise_to
from toolkit.behaviour import (FACING, FIRST_FACING, FIRST_FREE, FIRST_RAISED, FREE, OPEN, RAISED, STRANGER, ActionModel,
                               Habit)
from toolkit.cards import FULL_DECK, to_cards, to_mask
from toolkit.clock import Budget, Level
from toolkit.config import LIMITS
from toolkit.odds import OddsEngine
from toolkit.ranges import STRANGER_TRUST, Range
from toolkit.reader import OpponentReader, Seen
from toolkit.safe import SafeBot
from toolkit.tracker import RangeTracker


def test_start_lists_every_hand():
    opp = Range.start(2, FULL_DECK & ~to_mask(["As", "Kd"]))
    assert len(opp) == 1225 and opp.complete and opp.effective_size() == pytest.approx(1225)
    shown = Range.start(7, FULL_DECK, known=to_mask(["As", "Kd", "2c", "3c", "4c"]))
    assert len(shown) == 47 * 46 / 2
    assert ((shown.hands & to_mask(["As", "Kd"])) == to_mask(["As", "Kd"])).all()


def test_large_hands_are_sampled_fairly():
    rng = np.random.default_rng(1)
    unseen = FULL_DECK & ~to_mask(["As", "Kd"])
    opp = Range.start(7, unseen, known=to_mask(["2c"]), rng=rng)
    assert not opp.complete and len(opp) == Range.SAMPLE
    assert all(int(h).bit_count() == 7 for h in opp.hands)
    assert ((opp.hands & ~unseen) == 0).all() and ((opp.hands & to_mask(["2c"])) != 0).all()
    # Each other unseen card should appear in about 6 of every 49 hands.
    share = ((opp.hands & to_mask(["Qh"])) != 0).mean()
    assert share == pytest.approx(6 / 49, abs=0.02)


def test_seen_and_shown_cards():
    opp = Range.start(2, FULL_DECK)
    assert len(opp.without(to_mask(["As"]))) == 51 * 50 / 2
    assert len(opp.holding(to_mask(["As"]))) == 51
    assert opp.holding(to_mask(["As"])).weights.sum() == pytest.approx(1)
    assert len(opp.holding(to_mask(["As"])).without(to_mask(["As"]))) == 0


def test_update_is_bayes_rule():
    opp = Range(np.array([1, 2, 4]), np.array([0.5, 0.3, 0.2]))
    chance = np.array([0.1, 0.5, 0.9])
    by_hand = np.array([0.05, 0.15, 0.18]) / 0.38
    assert opp.update(chance, trust=1.0).weights == pytest.approx(by_hand)
    assert opp.weights == pytest.approx([0.5, 0.3, 0.2])        # the original is untouched
    assert opp.update(np.zeros(3)) is opp                       # an "impossible" action teaches nothing


def test_no_hand_is_ever_ruled_out():
    """After any number of actions the model calls impossible, a hand keeps some weight."""
    opp = Range(np.array([1, 2]), np.array([0.5, 0.5]))
    once = opp.update(np.array([0.0, 1.0]), trust=0.85)
    assert once.weights[0] == pytest.approx(0.075)
    assert once.update(np.array([1.0, 0.0]), trust=0.85).weights[0] > 0.4


SPOTS = [(FREE, 0.0), (FIRST_FREE, 0.0), (OPEN, 1 / 3), (FIRST_FACING, 0.1), (FIRST_FACING, 0.6), (FIRST_RAISED, 0.5),
         (FACING, 0.38), (FACING, 0.75), (RAISED, 0.5)]


@pytest.mark.parametrize("spot, price", SPOTS)
@pytest.mark.parametrize("free", [True, False])
def test_action_chances_add_up(spot, price, free):
    s = np.linspace(0, 1, 101)
    chances = ActionModel().chances(spot, s, price, free)
    assert sum(chances.values()) == pytest.approx(np.ones(101))
    assert all((c >= 0).all() and (c <= 1).all() for c in chances.values())


@pytest.mark.parametrize("often", [0.02, 0.1, 0.35, 0.6, 0.9])
@pytest.mark.parametrize("width", [0.2, 0.5, 1.0])
def test_habits_mean_what_they_say(often, width):
    """Averaged over all hands, the curves give exactly the stated betting and folding rates."""
    s = np.linspace(0, 1, 20001)
    habit = Habit(often=often, low=0.01, high=0.95, width=width, folds=1.2, fold_width=width)
    assert habit.aggression(s).mean() == pytest.approx(often, abs=0.003)
    assert (np.diff(habit.aggression(s)) >= 0).all()            # better hands never bet less
    for price in (0.05, 0.38, 0.7):
        assert habit.folding(s, price).mean() == pytest.approx(min(0.97, 1.2 * price), abs=0.003)
        assert (np.diff(habit.folding(s, price)) <= 0).all()
        assert habit.folding(s, price)[-1] < 0.001              # the best hand never folds


def test_big_bets_point_to_strong_hands():
    s, seen = np.linspace(0, 1, 101), Seen("river", "bet", 0, 0.0, 0.0, (), True, FREE, False)
    typical = [np.average(s, weights=ActionModel().likelihood(seen._replace(size=size), s)) for size in (0.3, 0.75, 1.8)]
    assert typical[0] < typical[1] - 0.05 and typical[1] < typical[2] - 0.05


def test_reader_matches_what_really_happened(stage):
    """Random hands in the organisers' engine: compare with the true action list, including the
    very last action of each hand, which we only learn when it is over."""
    random.seed(11)
    rng = random.Random(12)
    kinds = {"ActionRaise": "raise", "ActionCall": "call", "ActionCheck": "check", "ActionFold": "fold"}
    compared = folds = 0
    for hand in range(3000):
        s = stage.new_hand()
        me = hand % 2
        reader, found, truth, last = OpponentReader(stage.variant), [], [], None
        while type(s).__name__ == "GameState":
            seat, view = s.dealer % 2, stage.view(s)
            move = _random_move(stage, s, view, rng)
            if rng.random() < 0.15 and "ActionFold" in {c.__name__ for c in view.legal_actions}:
                move = stage.engine.ActionFold()
            name = type(move).__name__
            betting = name in kinds
            if seat == me:
                obs = last = stage.variant.observe(stage.info(), view)
                found += [(e.kind, e.to) for e in reader.read(obs)]
                assert found == truth, (hand, s.street)     # also at auctions and exchanges
                compared += len(truth)
                reader.acted(obs, Action(kinds.get(name, "special"), getattr(move, "amount", None))
                             if betting else Action(next(iter(stage.variant.special_classes))))
            elif betting:
                kind = kinds[name]
                if kind == "raise":
                    kind = "raise" if max(s.wagers) > 0 else "bet"
                    to = move.amount
                else:
                    to = max(s.wagers) if name == "ActionCall" else s.wagers[seat]
                truth.append((kind, to))
            before, s = s, s.apply_action(move)
        if last is None:                    # the small blind folded before we had a turn
            assert me == 1 and truth == [("fold", 10)]
            last = replace(stage.variant.observe(stage.info(), stage.view(stage.new_hand())), is_bb=True)
        # The end of the hand, as our bot sees it: level wagers mean a showdown.
        end = s.parent_state
        over = replace(last, terminal=True, street=stage.view(before).street,
                       my_wager=end.wagers[me], opp_wager=end.wagers[1 - me])
        found += [(e.kind, e.to) for e in reader.finish(over)]
        assert found == truth, (hand, "end")
        assert reader.finish(over) == []                    # reported once
        folds += bool(truth) and truth[-1][0] == "fold"
    assert compared > 5000 and folds > 200


def test_tracker_stays_right_when_the_wrapper_steps_in(stage):
    """A strategy that crashes and over-raises: the tracker must follow what was really played."""
    rng = random.Random(4)

    class Unruly(PotOdds):
        def decide(self, obs, budget):
            action, roll = super().decide(obs, budget), rng.random()
            if roll < 0.1:
                raise ValueError("a bug in the strategy")
            return raise_to(99999) if roll < 0.3 else action

        def on_hand_start(self, obs, budget):
            if rng.random() < 0.1:
                raise ValueError("the hand start can fail too")
            super().on_hand_start(obs, budget)

    random.seed(3)
    strategy = Unruly(stage.variant)
    bot = SafeBot(strategy, stage.variant, stage.actions, LIMITS)
    bot.MAX_TRACES = 0
    engine_actions = {c.__name__: c for c in stage.engine.DECODE_ACTION.values()}
    kinds = {"ActionRaise": "raise", "ActionCall": "call", "ActionCheck": "check"}
    for hand in range(400):
        s, me, truth, started = stage.new_hand(), hand % 2, [], False
        while type(s).__name__ == "GameState":
            seat, view, info = s.dealer % 2, stage.view(s), stage.info(hand=1 + hand)
            if seat == me:
                if not started:
                    bot.on_hand_start(info, view)
                    started = True
                move = bot.get_move(info, view)
                assert [(e.kind, e.to) for e in strategy.tracker.log] == truth
                move = engine_actions[type(move).__name__](*move)
            else:
                move = _random_move(stage, s, view, rng)
                kind = kinds.get(type(move).__name__)
                if kind == "raise":
                    truth.append(("raise" if max(s.wagers) > 0 else "bet", move.amount))
                elif kind:
                    truth.append((kind, max(s.wagers) if kind == "call" else s.wagers[seat]))
            s = s.apply_action(move)
    assert bot.stats["errors"] > 50 and bot.stats["repaired"] > 50


def test_the_bot_gets_cheaper_at_lower_levels(prelims):
    """Processor time per hand must fall clearly from one level to the next."""
    spent = {}
    for level in (Level.FULL, Level.REDUCED, Level.MINIMAL):
        random.seed(1)
        rng, strategy, total = random.Random(2), PotOdds(prelims.variant), 0.0
        for hand in range(250):
            s = prelims.new_hand()
            while type(s).__name__ == "GameState":
                view = prelims.view(s)
                if s.dealer % 2 == hand % 2:
                    obs = prelims.variant.observe(prelims.info(hand=1 + hand), view)
                    started = time.process_time()
                    action = strategy.decide(obs, Budget(level, 1.0, 1.0, time.perf_counter))
                    strategy.acted(obs, action)
                    total += time.process_time() - started
                s = s.apply_action(_random_move(prelims, s, view, rng))
        spent[level] = total
    assert spent[Level.REDUCED] < 0.6 * spent[Level.FULL]
    assert spent[Level.MINIMAL] < 0.45 * spent[Level.FULL]
    assert spent[Level.MINIMAL] <= 1.05 * spent[Level.REDUCED]


def test_same_observation_is_counted_once(prelims):
    tracker = RangeTracker(prelims.variant, OddsEngine(seed=1), ActionModel())
    s = prelims.new_hand().apply_action(prelims.engine.ActionRaise(100))
    obs = prelims.variant.observe(prelims.info(), prelims.view(s))
    once = tracker.see(obs)             # no start() call: it must notice the new hand itself
    assert len(tracker.log) == 1 and once.effective_size() < 1200
    assert tracker.see(obs) is once and len(tracker.log) == 1


def test_ranges_are_steady_before_the_board_without_a_table(prelims):
    """In a game with no stored table, two runs must agree on what an opening raise means."""
    s = prelims.new_hand().apply_action(prelims.engine.ActionRaise(100))
    obs = prelims.variant.observe(prelims.info(), prelims.view(s))
    weights = [RangeTracker(prelims.variant, OddsEngine(seed=seed), ActionModel()).see(obs).weights
               for seed in (1, 2)]
    assert np.abs(weights[0] - weights[1]).sum() / 2 < 0.05     # share of weight that differs


def test_reader_measures_bet_sizes(prelims):
    """Limp, big blind raises to 60: 40 more into a pot of 40 is a full-pot raise."""
    e, reader = prelims.engine, OpponentReader(prelims.variant)
    s = prelims.new_hand()
    obs = prelims.variant.observe(prelims.info(), prelims.view(s))
    assert reader.read(obs) == []
    reader.acted(obs, Action("call"))
    s = s.apply_action(e.ActionCall()).apply_action(e.ActionRaise(60))
    event, = reader.read(prelims.variant.observe(prelims.info(), prelims.view(s)))
    assert (event.kind, event.to, event.size, event.price) == ("raise", 60, 1.0, 0.0)
    assert event.spot == FIRST_FREE and not event.all_in


def test_reader_names_the_situation(prelims):
    """Small blind opens, we raise, they raise back all-in: different situations."""
    e, reader = prelims.engine, OpponentReader(prelims.variant)
    look = lambda state: prelims.variant.observe(prelims.info(), prelims.view(state))
    s = prelims.new_hand().apply_action(e.ActionRaise(60))
    first, = reader.read(look(s))
    assert first.spot == OPEN and first.price == pytest.approx(1 / 3)
    reader.acted(look(s), Action("raise", 180))
    s = s.apply_action(e.ActionRaise(180)).apply_action(e.ActionRaise(5000))
    second, = reader.read(look(s))
    assert second.spot == FIRST_RAISED and second.all_in
    assert second.price == pytest.approx(120 / 240)


def test_facing_a_bet_is_not_the_same_as_being_raised(prelims):
    """We open, the big blind answers our raise. On the flop it bets, we raise, it calls."""
    e, reader = prelims.engine, OpponentReader(prelims.variant)
    look = lambda state: prelims.variant.observe(prelims.info(), prelims.view(state))
    s = prelims.new_hand()
    reader.acted(look(s), Action("raise", 60))
    s = s.apply_action(e.ActionRaise(60)).apply_action(e.ActionCall())
    called, = reader.read(look(s.apply_action(e.ActionBid(0))))
    assert (called.kind, called.spot) == ("call", FIRST_FACING)
    s = s.apply_action(e.ActionBid(0)).apply_action(e.ActionBid(0)).apply_action(e.ActionRaise(60))
    bet, = reader.read(look(s))
    assert (bet.kind, bet.spot) == ("bet", FREE)
    reader.acted(look(s), Action("raise", 200))
    s = s.apply_action(e.ActionRaise(200)).apply_action(e.ActionCall()).apply_action(e.ActionCheck())
    answer = [event for event in reader.read(look(s)) if event.street == "flop"]
    assert [(event.kind, event.spot) for event in answer] == [("call", RAISED)]


def test_a_forced_check_says_nothing():
    s = np.linspace(0, 1, 11)
    m = ActionModel()
    seen = Seen("river", "check", 0, 0.0, 0.0, (), False, FREE, False)
    assert m.likelihood(seen, s) == pytest.approx(np.ones(11))
    # Facing an all-in, the best hands can only call, so calling must not count against them.
    call = seen._replace(kind="call", price=0.5, spot=FACING)
    assert m.likelihood(call, s)[-1] > 0.95 > 0.6 > m.likelihood(call._replace(free=True), s)[-1]


def test_tracker_uses_shown_cards_and_board(prelims):
    odds = OddsEngine(seed=1)
    tracker = RangeTracker(prelims.variant, odds, ActionModel())
    obs = prelims.variant.observe(prelims.info(), prelims.view(prelims.new_hand()))
    obs = replace(obs, hand=("As", "Kd"), is_bb=True)
    tracker.start(obs)
    assert len(tracker.range) == 1225
    flop = replace(obs, street="flop", board=("2c", "7h", "9d"), opp_cards=("Qh",))
    opp = tracker.see(flop)
    assert len(opp) == 46                       # one card shown, 47 unseen cards less the queen
    assert all("Qh" in to_cards(h) for h in opp.hands[:5])
    assert opp.weights.sum() == pytest.approx(1)


def test_tracker_judges_shown_hands_against_all_hands(prelims):
    """After they show a card, their bets are still judged by how good a hand is overall."""
    odds, asked = OddsEngine(seed=1), []
    tracker = RangeTracker(prelims.variant, odds, ActionModel())
    real = odds.strengths

    def spy(hands, board, board_size, known=0, among=None, **rest):
        asked.append((len(hands), among))
        return real(hands, board, board_size, known=known, among=among, **rest)

    odds.strengths = spy
    first = prelims.variant.observe(prelims.info(), prelims.view(prelims.new_hand()))
    base = replace(first, hand=("Kd", "Qd"), is_bb=True, street="flop", board=("2c", "7h", "9d"),
                   opp_cards=("As",), my_wager=0, opp_wager=0, my_stack=4900, opp_stack=4900, pot=200, to_call=0)
    tracker.start(base)
    tracker.see(base)
    tracker.acted(base, Action("check"))
    opp = tracker.see(replace(base, opp_wager=100, opp_stack=4800, pot=300, to_call=100))
    assert [e.kind for e in tracker.log] == ["bet"]
    assert asked[-1][0] > 1000              # not just the 46 hands that hold the ace
    # Two aces should gain weight from the bet, and ace-three offsuit should lose some.
    weight = lambda text: opp.weights[opp.hands == to_mask(text.split())][0]
    assert weight("As Ah") > 1 / 46 > weight("As 3h")


def _simulate(model_of_truth, model_we_use, trust, hands, seed):
    """River spots where the opponent bets or checks as `model_of_truth` says.

    Returns squared prediction errors (for "do I win?") without and with the update.
    """
    rng = np.random.default_rng(seed)
    odds = OddsEngine(seed=seed)
    plain, updated = [], []
    for _ in range(hands):
        cards = 1 << rng.permutation(52)[:9].astype(np.int64)
        mine, theirs, board = int(cards[:2].sum()), int(cards[2:4].sum()), int(cards[4:].sum())
        opp = Range.start(2, FULL_DECK & ~(mine | board))
        s = odds.strengths(opp.hands, board, 5, known=mine)
        actual = int(np.flatnonzero(opp.hands == theirs)[0])
        bets = rng.random() < model_of_truth.chances(FREE, s)["bet"][actual]
        seen = Seen("river", "bet" if bets else "check", 0, 0.75, 0.0, (), True, FREE, False)
        after = opp.update(model_we_use.likelihood(seen, s), trust)
        won = odds.equity(mine, board, Range(np.array([theirs]), np.ones(1)), 5).value
        plain.append((odds.equity(mine, board, opp, 5).value - won) ** 2)
        updated.append((odds.equity(mine, board, after, 5).value - won) ** 2)
    return np.array(plain), np.array(updated)


def test_updating_improves_predictions():
    """Reading a bet or check must predict showdowns better than ignoring it."""
    plain, updated = _simulate(ActionModel(), ActionModel(), STRANGER_TRUST, 3000, seed=1)
    gain = plain - updated
    assert gain.mean() - 1.96 * gain.std() / len(gain) ** 0.5 > 0


def test_wrong_model_does_limited_harm():
    """Against someone whose bets mean nothing, the floor on trust limits the damage."""
    random_bettor = ActionModel({**STRANGER, FREE: Habit(often=0.5, low=0.5, high=0.51, width=0.5)})
    _, careful = _simulate(random_bettor, ActionModel(), STRANGER_TRUST, 3000, seed=2)
    plain, certain = _simulate(random_bettor, ActionModel(), 1.0, 3000, seed=2)
    assert plain.mean() < careful.mean() < certain.mean()
    assert careful.mean() - plain.mean() < 0.02
