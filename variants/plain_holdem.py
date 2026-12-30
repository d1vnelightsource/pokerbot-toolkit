"""Ordinary heads-up no-limit Hold'em: no special phases. Used to play outside opponents."""
from variants.holdem import Holdem


class PlainHoldem(Holdem):
    name = "plain_holdem"
