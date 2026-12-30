"""What all games with two private and five shared cards have in common: the tables made for them."""
from toolkit.solution_data import SOLUTION
from toolkit.start_data import START_DATA
from toolkit.worth_data import WORTH
from variants.base import Variant


class Holdem(Variant):
    solution, worth, start_data = SOLUTION, WORTH, START_DATA
