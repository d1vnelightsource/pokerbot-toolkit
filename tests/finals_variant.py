"""Just enough of the finals game to run the safe wrapper in its engine.

Test support only: how many cards each pass needs, and nothing about strategy.
The real Anaconda module is written from scratch in the Stage 5 rehearsal.
"""
from toolkit.actions import Action
from variants.base import Variant


class FinalsRules(Variant):
    name = "finals_rules"
    special_classes = {"pass": "ActionPass"}
    hole_cards, board_cards, first_street, limp_reopens = 7, 0, "Betting#1", True
    rounds = ("Betting#1", "Betting#2", "Betting#3")
    counts = {"TriplePass": 3, "DoublePass": 2, "SinglePass": 1}

    def default_special(self, obs, kind):
        return Action("pass", list(range(self.counts[obs.street])))

    def fix_special(self, obs, action):
        cards = list(action.value)
        legal = (len(cards) == self.counts[obs.street] == len(set(cards))
                 and all(type(c) is int and 0 <= c < 7 for c in cards))
        return Action("pass", cards) if legal else None

    def opp_cards(self, state):
        return state.opp_hand
