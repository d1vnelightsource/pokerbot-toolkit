"""What a game variant must tell the toolkit. One subclass per game.

This file must not need numpy, nor may a variant that only describes rules: our safe first upload has
to run even where numpy is missing. What needs it is chosen in toolkit/odds.py and knowledge.py.
"""
from toolkit.actions import STANDARD_CLASSES, Obs


class SpecialPlay:
    """How we play the phases that only this game has (auction, exchange, extra cards).

    One object per match. The main strategy knows nothing about these phases: it passes them on
    to this object, and tells it about everything that happens afterwards.
    """

    sloppy = 0.0        # random error in judging choices, for opponents of different skill

    def __init__(self, variant):
        self.variant = variant

    def act(self, obs, kind, equity, theirs=None):
        """An action for a special phase. `equity`: our chance to win against `theirs`, the range of
        hands they may hold (None for simple bots that don't keep track of it)."""
        return self.variant.default_special(obs, kind)

    def saw(self, obs):
        """Any later observation of the hand, for learning how the phase turned out."""


class Variant:
    name = "base"
    special_play = SpecialPlay
    knowledge = None        # what can be known about their hand; None: as in toolkit/knowledge.py
    showdown = None         # for another ranking of hands: a method that returns an object like Showdown

    # Special actions beyond fold/check/call/raise: our kind -> organisers' class name.
    special_classes = {}

    hole_cards = 2          # private cards per player
    board_cards = 5         # shared cards at showdown
    use_hole = None         # exactly so many private cards must be used; None: simply the best five count
    first_street = "pre-flop"
    rounds = ("pre-flop", "flop", "turn", "river")      # betting rounds, in order
    limp_reopens = False    # True if the small blind acts again after limp, check (2026 finals engine)

    def __init__(self, limits):
        self.limits = limits
        self.classes = {**STANDARD_CLASSES, **self.special_classes}
        self._kind_of = {cls: kind for kind, cls in self.classes.items()}

    # Tables made offline by tools/solve.py. Without them the main strategy does not know what
    # later betting is worth, nor how a balanced player acts, but it still plays.
    solution = None         # the solved simplified game, see toolkit/blueprint.py
    worth = None            # value of later betting, see toolkit/advisor.py
    # How firmly to hold on to the solved strategy against an opponent who seems balanced, too (see
    # Advisor.tilt). 0: always use our own estimates, which is right if the simplified game is far
    # from the real one, as in Hold'em. Test it with tools/sweep.py.
    firmness = 0.0
    # How a typical player acts, from tools/fit_strangers.py. None: as in Hold'em.
    people = shapes = None

    # How good starting hands are. Against each other: for two private cards toolkit/start_table.py, for
    # three toolkit/start_matrix.py. For more, only their places: toolkit/start_places.py.
    start_data = start_chances = start_places = None

    # --- override these for a new game -------------------------------------
    def hand_size(self, street):
        """Private cards each player holds on this street, for games in which that changes."""
        return self.hole_cards

    def first_round(self, street):
        """Is this the betting round with the blinds?"""
        return street == self.first_street

    def acts_first(self, obs):
        """Small blind opens the first round, big blind opens every later one."""
        return obs.is_bb != self.first_round(obs.street)

    def rounds_left(self, street):
        """Betting rounds still to come after this one."""
        return len(self.rounds) - 1 - self.rounds.index(street)

    def check_ends_round(self, obs):
        """If we check now, is the betting on this street over?"""
        if self.first_round(obs.street):
            return not (obs.is_bb and self.limp_reopens)
        return not self.acts_first(obs)

    def call_ends_round(self, obs):
        """If we call now, is the betting on this street over? Not after a limp: the big blind
        may still raise."""
        return not (self.first_round(obs.street) and not obs.is_bb and obs.opp_wager <= self.limits.big_blind)

    def default_special(self, obs, kind):
        """A legal, harmless action for a special phase (bid 0, a valid pass...).

        Must read nothing from `obs` except `obs.street`: in an emergency the
        wrapper passes the organisers' raw state instead.
        """
        raise NotImplementedError(kind)

    def fix_special(self, obs, action):
        """Return a legal version of a special action, or None if it makes no sense."""
        raise NotImplementedError(action.kind)

    def opp_cards(self, state):
        """Opponent cards we have been shown, from the public state only."""
        return ()

    # --- shared ------------------------------------------------------------
    def kinds(self, state):
        """Legal kinds. A class we don't know keeps its own name, so it gets noticed."""
        return frozenset(self._kind_of.get(c.__name__, c.__name__) for c in state.legal_actions)

    def observe(self, info, state):
        low, high = state.raise_bounds
        return Obs(
            street=state.street,
            hand=tuple(state.my_hand),
            board=tuple(getattr(state, "board", ())),
            opp_cards=tuple(self.opp_cards(state)),
            my_stack=state.my_chips,
            opp_stack=state.opp_chips,
            my_wager=state.my_wager,
            opp_wager=state.opp_wager,
            pot=state.pot,
            to_call=max(0, state.cost_to_call),
            is_bb=state.is_bb,
            kinds=self.kinds(state),
            raise_min=low,
            raise_max=high,
            hand_num=info.round_num,
            hands_left=max(1, self.limits.hands - info.round_num + 1),
            bankroll=info.bankroll,
            time_bank=info.time_bank,
            payoff=state.payoff,
            terminal=state.is_terminal,
        )
