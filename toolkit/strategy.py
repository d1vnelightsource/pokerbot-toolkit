"""The interface every strategy implements."""
import random
import time


class Strategy:
    """`decide` returns an Action. Everything it does is checked by SafeBot.

    Take random numbers from `self.rng` and pass `self.now` to anything that needs a
    clock. The arena sets both, which makes every match exactly repeatable.
    """

    def __init__(self, variant, seed=None, now=time.perf_counter):
        self.variant = variant
        self.now = now
        self.seed = random.SystemRandom().getrandbits(64) if seed is None else seed
        self.rng = random.Random(self.seed)
        self.special = variant.special_play(variant)        # how this game's special phases are played

    def on_hand_start(self, obs, budget):
        """Call super() if you override this. It restarts the random numbers from the deal,
        so matches differ from each other but the same deal always replays the same way.
        Our cards are secret, so an opponent can't predict these numbers."""
        self.rng.seed(f"{self.seed} {obs.hand_num} {obs.hand}")

    def on_hand_end(self, obs, budget):
        pass

    def acted(self, obs, action):
        """Told after each decision what was really played.

        This can differ from what `decide` returned: the wrapper may have made it
        legal, or replaced it after an error. Bookkeeping only; it gets very little time.
        """

    def decide(self, obs, budget):
        raise NotImplementedError
