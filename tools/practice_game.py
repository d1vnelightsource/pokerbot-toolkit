"""Make a new game out of the organisers' engine, to practise adapting the toolkit.

    python -m tools.practice_game omaha

Copies last year's prelims engine and client to build/games/<name> and changes a few lines in the
copy. The organisers' own files stay untouched. Add your own changes to GAMES below and give the game
an entry in arena/games.py: that is a new variant nobody has a bot for yet.
"""
import argparse
import shutil

from arena.games import REFERENCE, ROOT

EVERYWHERE = "everywhere"       # replace all occurrences instead of the only one

# --- omaha: four private cards, exactly two of which must be used. The auction stays --------------------

TWO_AND_THREE = '''
from itertools import combinations


def two_and_three(hand, board):
    """The best hand made of exactly two private and three shared cards."""
    return max(eval7.evaluate([*two, *three]) for two in combinations(hand, 2) for three in combinations(board, 3))

# Actions ---'''

OMAHA = {"engine.py": [
    ("hands = [deck.deal(2), deck.deal(2)]", "hands = [deck.deal(4), deck.deal(4)]"),
    ("eval7.evaluate(self.deck.peek(5) + self.hands[0])", "two_and_three(self.hands[0], self.deck.peek(5))"),
    ("eval7.evaluate(self.deck.peek(5) + self.hands[1])", "two_and_three(self.hands[1], self.deck.peek(5))"),
    ("\n# Actions ---", TWO_AND_THREE),
]}

# --- toss: the game of MIT Pokerbots 2026, in our organisers' format --------------------------------------
#
# Three private cards each. After the first betting round two shared cards are dealt. Then the big blind
# throws one private card onto the board, face up, and after that the small blind does the same. Betting,
# turn, betting, river, betting. The best five of the two private and six shared cards win.
#
# The board lists the flop, the big blind's card, the small blind's card, the turn, the river. The new
# action is ActionToss(index), the position of the card in one's hand. Invalid answers throw the first card.
# Checked hand by hand against MIT's own engine in tests/test_toss_engine.py.

# In their code the auction becomes the phase in which cards are thrown, and the bids are the thrown cards.
TOSS_BOARD = '''    def board(self):
        """The shared cards: from the deck, and those the players have thrown."""
        dealt = self.deck.peek(self.street)
        return dealt[:2] + [c for c in self.bids[::-1] if c is not None] + dealt[2:]

    def calculate_result(self):'''
TOSS_STEP = '''if isinstance(action, ActionToss):
            hands, thrown = [list(h) for h in self.hands], list(self.bids)
            thrown[active] = hands[active].pop(action.index)
            more = None in thrown
            return GameState(self.dealer + 1 if more else 1, self.street, more, thrown, self.wagers, self.chips, hands, self.opp_hands, self.deck, self)

        if False:'''
TOSS_CLIENT_STEP = '''if isinstance(action, ActionToss):
            hands, thrown = [list(h) for h in self.hands], list(self.bids)
            if hands[active]:       # only our own cards are known
                hands[active].pop(action.index)
            thrown[active] = True
            more = None in thrown
            return GameState(self.dealer + 1 if more else 1, self.street, more, thrown, self.wagers, self.chips, hands, self.opp_hands, self.community_cards, self)

        if False:'''

TOSS = {
    "engine.py": [
        ("if isinstance(action, ActionBid):\n            self", TOSS_STEP + "\n            self"),
        ("ActionBid = namedtuple('ActionBid', ['amount'])", "ActionToss = namedtuple('ActionToss', ['index'])"),
        ("ActionBid", "ActionToss", EVERYWHERE),
        ("'A'", "'X'", EVERYWHERE),
        ("' bids ' + str(action.amount)", "' throws card ' + str(action.index)"),
        ("code = 'X' + str(action.amount)", "code = 'X' + str(action.index)"),
        ("deck.deal(2), deck.deal(2)", "deck.deal(3), deck.deal(3)"),
        ("    def calculate_result(self):", TOSS_BOARD),
        ("self.deck.peek(5) + self.hands[0]", "self.board() + self.hands[0]"),
        ("self.deck.peek(5) + self.hands[1]", "self.board() + self.hands[1]"),
        ("if self.street == 5:", "if self.street == 4:"),
        ("GameState(1, 3, True,", "GameState(1, 2, True,"),
        ("max_bid = self.chips[active_idx]", "max_bid = len(self.hands[active_idx]) - 1"),
        ("if state.street == 3 and state.auction is False and state.dealer == 1:", "if False:"),
        ("elif state.street > 0 and state.dealer == 1:", "elif state.street > 0 and (state.dealer == 1 or state.auction):"),
        ("board = state.deck.peek(state.street)", "board = state.board()"),
        ("STREET_LABELS[state.street - 3]", "STREET_LABELS[state.street - 2]"),
        ("if previous_auction and not", "if False and not"),
    ],
    "bots/pkbot/actions.py": [("ActionBid = namedtuple('ActionBid', ['amount'])", "ActionToss = namedtuple('ActionToss', ['index'])")],
    "bots/pkbot/base.py": [("ActionBid", "ActionToss", EVERYWHERE)],
    "bots/pkbot/runner.py": [
        ("ActionBid", "ActionToss", EVERYWHERE),
        ("code = 'A' + str(action.amount)", "code = 'X' + str(action.index)"),
        ("clause[0] == 'A'", "clause[0] == 'X'"),
    ],
    "bots/pkbot/states.py": [
        ("if isinstance(action, ActionBid):\n            self", TOSS_CLIENT_STEP + "\n            self"),
        ("ActionBid", "ActionToss", EVERYWHERE),
        ("return 'auction'", "return 'toss'"),
        ("            3: 'flop',\n            4: 'turn',\n            5: 'river'", "            2: 'flop',\n            3: 'turn',\n            4: 'river'"),
        ("if self.street == 5:", "if self.street == 4:"),
        ("GameState(1, 3, True,", "GameState(1, 2, True,"),
    ],
}

GAMES = {"omaha": OMAHA, "toss": TOSS}


def edited(text, changes, name):
    for old, new, *how in changes:
        found = text.count(old)
        if found != 1 and not (how and found):
            raise SystemExit(f"{name} is not the file this was written for: {old!r} found {found} times")
        text = text.replace(old, new)
    return text


def make(name):
    """Build the game afresh and return its folder."""
    source, folder = REFERENCE / "prelims", ROOT / "build" / "games" / name
    shutil.copytree(source / "bots" / "pkbot", folder / "bots" / "pkbot", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(source / "engine.py", folder / "engine.py")
    for file, changes in GAMES[name].items():
        path = folder / file
        path.write_text(edited(path.read_text(), changes, file))
    return folder


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", choices=GAMES)
    print("made", make(ap.parse_args().name).relative_to(ROOT))


if __name__ == "__main__":
    main()
