"""A practice game (tools/practice_game.py): Sneak Peek with four private cards, exactly two of which must be used."""
from variants.omaha_solution import OMAHA_SOLUTION
from variants.omaha_start import OMAHA_START
from variants.omaha_worth import OMAHA_WORTH
from variants.sneak_peek import SneakPeek


class SneakPeekOmaha(SneakPeek):
    name = "sneak_peek_omaha"
    hole_cards, use_hole = 4, 2
    solution, worth, start_places = OMAHA_SOLUTION, OMAHA_WORTH, OMAHA_START
