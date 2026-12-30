"""The experiment tools: a sweep must change what it says, and the outside test must read
Slumbot's protocol correctly."""
from types import SimpleNamespace

import pytest

from arena import fast
from arena.roster import file_for
from arena.duels import fixed_copy
from tools import slumbot
from tools.measure_reading import watch
from tools.slumbot import LIMITS, ShownHoldem, as_state, follow
from tools.solve import table_name
from tools.sweep import variant_file


def test_a_sweep_changes_exactly_what_was_asked():
    fast.use_stage("prelims")
    base = fast.load_bot(file_for("prelims", "bots.core:Core"))
    changed = fast.load_bot(variant_file("prelims", "bots.core:Core",
                                         "TRUST=0.41; OpponentModel.MEMORY=9; LIMITS.ranking_by_wins=True"))
    assert (changed.Core.TRUST, changed.OpponentModel.MEMORY, changed.LIMITS.ranking_by_wins) == (0.41, 9, True)
    assert base.Core.TRUST != 0.41 and base.OpponentModel.MEMORY != 9 and base.LIMITS.ranking_by_wins is False
    assert changed.Core.TUNING == changed.Tuning()


def test_tables_of_two_games_never_share_a_name():
    """All modules of a bot end up in one file. Hold'em's own tables keep their short names."""
    assert table_name("variants/mygame_solution.py", "SOLUTION") == "MYGAME_SOLUTION"
    assert table_name("toolkit/solution_data.py", "SOLUTION") == "SOLUTION"


@pytest.mark.parametrize("stage", ["prelims", "omaha", "toss"])
def test_our_reading_of_the_opponent_can_be_measured(stage):
    """The tool looks inside the main strategy, so changes there can break it unnoticed."""
    ours, theirs = (fixed_copy(f"{file_for(stage, n)}@MINIMAL") for n in ("bots.core:Core", "regulars"))
    rows = watch((stage, ours, theirs, "reading-test"), hands=80)
    assert len(rows) > 40 and rows.shape[1] == 6 and (rows[:, 3:] >= -1e-9).all() and (rows[:, 3:] <= 1 + 1e-9).all()
    # What we call the truth must be true: on average, someone who ignores all actions is not far off.
    assert abs(rows[:, 4].mean() - rows[:, 5].mean()) < 0.15 and 0 < rows[:, 2].mean() < 1


def test_long_changes_that_start_alike_get_files_of_their_own():
    long = "TUNING=Tuning(sizes=(0.4, 0.75, 1.25, 2.0), faith=1.0, their_bet=0.7, shaky=0.03, risk=0.00000{})"
    assert variant_file("prelims", "bots.core:Core", long.format(1)) != variant_file("prelims", "bots.core:Core", long.format(2))


# Player 0 is the small blind. (street, chips left, wagers on this street, who acts next)
@pytest.mark.parametrize("action, expected", [
    ("", (0, [19950, 19900], [50, 100], 0)),
    ("b200", (0, [19800, 19900], [200, 100], 1)),
    ("ck/", (1, [19900, 19900], [0, 0], 1)),
    ("b200c/kb300", (1, [19500, 19800], [300, 0], 1)),
    ("cb300c/kk/b200b800", (2, [18900, 19500], [800, 200], 1)),
    ("b20000c///", (3, [0, 0], [0, 0], 1))])
def test_slumbots_action_strings(action, expected):
    assert follow(action) == expected


def reply(action, client_pos, **more):
    return {"action": action, "client_pos": client_pos, "hole_cards": ["As", "Kd"], "board": [], **more}


def test_what_we_see_of_a_slumbot_hand():
    state = as_state(reply("b300", client_pos=0))           # position 0 is the big blind there
    assert state.is_bb and (state.cost_to_call, state.pot, state.my_wager) == (200, 400, 100)
    assert state.raise_bounds == (500, 20000)
    obs = ShownHoldem(LIMITS).observe(SimpleNamespace(round_num=1, bankroll=0, time_bank=1.0), state)
    assert obs.kinds == {"fold", "call", "raise"} and obs.street == "pre-flop"
    state = as_state(reply("b300c/", client_pos=1, board=["2c", "3c", "4c"]))
    assert not state.is_bb and state.street == "flop" and state.cost_to_call == 0
    all_in = as_state(reply("b20000", client_pos=0))
    assert {c.__name__ for c in all_in.legal_actions} == {"ActionFold", "ActionCall"}


def test_slumbots_cards_are_only_used_after_a_real_showdown():
    """The service also shows its cards when somebody folded. Learning from those would be cheating
    ourselves: no opponent in the competition does that."""
    cards = {"bot_hole_cards": ["2c", "7d"], "winnings": 100}
    assert as_state(reply("b300f", 1, **cards), over=True).opp_shown == []
    assert as_state(reply("ck/kk/kk/kk", 1, **cards), over=True).opp_shown == ["2c", "7d"]
    assert as_state(reply("b300", 0, bot_hole_cards=["2c", "7d"])).opp_shown == []


class StandIn:
    """Plays the server's part: deals the same cards every hand, and only ever checks or calls."""

    def __init__(self):
        self.pos, self.action, self.hands = 0, "", 0

    def __call__(self, what, data):
        if what == "new_hand":
            self.pos, self.action, self.hands = 1 - self.pos, "", self.hands + 1
        else:
            self.action += data["incr"]
        while True:
            street, stacks, wagers, actor = follow(self.action)
            here = self.action.split("/")[-1]
            shown = {"bot_hole_cards": ["2c", "7d"], "token": "t",
                     "board": ["2h", "7h", "Jc", "Qd", "3s"][:(0, 3, 4, 5)[street]]}
            if here.endswith("f"):
                return {**reply(self.action, self.pos), **shown, "winnings": -100}
            if here in ("ck", "kk") or here.endswith("c") and here != "c":      # this round is over
                if street == 3:
                    return {**reply(self.action, self.pos), **shown, "winnings": -500}
                self.action += "/" * (3 - street if 0 in stacks else 1)
                if 0 in stacks:
                    self.action = self.action.rstrip("/") + "/" * (3 - self.action.rstrip("/").count("/"))
                    return {**reply(self.action, self.pos), **shown, "winnings": -20000,
                            "board": ["2h", "7h", "Jc", "Qd", "3s"]}
            elif actor == self.pos:                     # its turn: it sits where we don't
                self.action += "c" if wagers[1 - actor] > wagers[actor] else "k"
            else:
                return {**reply(self.action, self.pos), **shown}


def test_a_whole_session_with_a_stand_in_for_the_server(monkeypatch):
    server = StandIn()
    monkeypatch.setattr(slumbot, "ask", server)
    results, log, stats = slumbot.play(60, say=lambda *a, **k: None)
    assert len(results) == len(log) == server.hands == 60
    assert stats["errors"] == stats["fallback"] == stats["wrapper_errors"] == stats["repaired"] == 0
    assert any("b" in hand["action"].split("/", 1)[-1] for hand in log)         # and we did more than check


def test_luck_is_removed_from_slumbot_hands():
    """All-in before the flop with aces against kings: whatever comes, it counts as 82% of the pot."""
    aces = {"client_pos": 1, "hole_cards": ["As", "Ah"], "bot_hole_cards": ["Ks", "Kh"], "action": "b20000c///"}
    won = {**aces, "board": ["2c", "7d", "9h", "Jc", "3s"], "winnings": 20000}
    lost = {**aces, "board": ["2c", "7d", "Kd", "Jc", "3s"], "winnings": -20000}
    for value in slumbot.fair([won, lost]):
        assert value == pytest.approx(0.82 * 400 - 200, abs=20)
    folded = {**aces, "action": "b200f", "board": [], "winnings": 100}
    assert slumbot.fair([folded]) == [1.0]
