"""Starting point for a new game. Copy it, fill in what differs, delete what you don't need:

    cp variants/template.py variants/mygame.py

Then add the game to arena/games.py and run tests/test_every_game.py. docs/PLAYBOOK.md has the steps.
As it stands this is ordinary Hold'em.
"""
from toolkit.actions import Action, whole_chips
from variants.base import SpecialPlay
from variants.holdem import Holdem      # for other cards or streets use variants.base.Variant instead


class MySpecialPlay(SpecialPlay):
    """How we play the phase that only this game has. One object per match."""

    def act(self, obs, kind, equity, theirs=None):
        """Our action in the special phase. `equity`: our chance to win. `theirs`: the hands they may
        hold, with weights (a Range), or None for simple bots. Start with something harmless."""
        return self.variant.default_special(obs, kind)

    def saw(self, obs):
        """Called before each of our decisions. Learn here how the phase turned out."""


class MyGame(Holdem):
    name = "mygame"

    # --- the shape of the game ---------------------------------------------------------------
    hole_cards, board_cards = 2, 5                      # private cards each, shared cards at the end
    use_hole = None                                     # 2 if exactly two private cards must be used
    first_street = "pre-flop"                           # the names must match what pkbot sends exactly
    rounds = ("pre-flop", "flop", "turn", "river")      # betting rounds only, in order
    limp_reopens = False                                # does the small blind act again after limp, check?

    # --- special phases: our word -> the class in the organisers' pkbot/actions.py -------------
    special_classes = {}                                # for example {"bid": "ActionBid"}
    special_play = MySpecialPlay

    def default_special(self, obs, kind):
        """A legal, harmless action. Used in emergencies: read nothing but obs.street."""
        return Action(kind, 0)

    def fix_special(self, obs, action):
        """A legal version of a special action, or None if it makes no sense."""
        amount = whole_chips(action.value)
        return None if amount is None else Action(action.kind, max(0, min(amount, obs.my_stack)))

    def opp_cards(self, state):
        """Cards of theirs we have been shown, from the public state only. () if none."""
        return ()

    # --- if hands change or there is no board, also give the game its own `knowledge`: see
    #     toolkit/knowledge.py for the questions it must answer and variants/anaconda.py for an example.

    # --- made by the offline tools, once the game runs (docs/PLAYBOOK.md, steps 6 and 8) ------------
    # Import these from variants/mygame_solution.py and so on. Each is named like its file.
    # solution, worth = MYGAME_SOLUTION, MYGAME_WORTH
    # start_places = MYGAME_START                       # with three or more private cards
    # firmness = 0.2                                    # if the pure solver bot does well
