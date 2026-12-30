"""Bots that exist only to test the arena."""
import time

from bots.pot_odds import PotOdds
from bots.styles import Maniac
from toolkit.strategy import Strategy


class OtherManiac(Maniac):
    """The same player with other random numbers: exactly as good, but not a mirror image."""

    def __init__(self, variant, seed=None, now=time.perf_counter):
        super().__init__(variant, 4242, now)


class Weakened(PotOdds):
    """Our pot-odds bot with one flaw: it calls bets that are too expensive."""
    MARGIN = -0.12


class Crasher(Strategy):
    """Fails in a way our wrapper turns into check-or-fold."""

    def decide(self, obs, budget):
        raise RuntimeError("broken")
