"""A deliberately broken strategy, used to attack the safe wrapper."""
import time

from toolkit.actions import Action
from toolkit.strategy import Strategy


class Chaos(Strategy):
    HANG_RATE = 0.005

    def misbehave(self):
        r = self.rng
        if r.random() < self.HANG_RATE:
            style = r.randrange(4)
            if style == 0:
                while True:             # endless loop
                    pass
            if style == 1:
                time.sleep(5)
            if style == 2:
                while True:             # endless loop that hides ordinary errors
                    try:
                        time.sleep(0.001)
                    except Exception:
                        pass
            try:                        # swallows the first interrupt completely
                time.sleep(5)
            except BaseException:
                time.sleep(5)
        if r.random() < 0.15:
            style = r.randrange(5)
            if style == 0:
                raise ValueError("chaos")
            if style == 1:
                raise SystemExit(3)
            if style == 2:
                raise KeyboardInterrupt
            if style == 3:
                raise MemoryError
            return self.misbehave_deeply()
        return None

    def misbehave_deeply(self):
        return self.misbehave_deeply()

    def on_hand_start(self, obs, budget):
        super().on_hand_start(obs, budget)
        self.misbehave()

    def on_hand_end(self, obs, budget):
        self.misbehave()

    def acted(self, obs, action):
        self.misbehave()

    def decide(self, obs, budget):
        self.misbehave()
        r = self.rng
        kinds = ["fold", "check", "call", "raise", "bid", "pass", "nonsense", None]
        values = [None, 0, 1, -5, 19, 40, 5000, 10**12, 10**400, 0.5, 137.9, float("nan"), float("inf"),
                  -float("inf"), "40", "", True, [], [0, 1, 2], [0, 0, 0], [9, 8, 7], [0, 1], (6,), {}, 1j, b"1"]
        return r.choice([
            Action(r.choice(kinds), r.choice(values)),
            Action(r.choice(kinds), r.randint(-100, 6000)),
            r.choice(values),
            ("raise", 100),
        ])


class AlwaysHang(Strategy):
    """Every callback runs forever."""

    def on_hand_start(self, obs, budget):
        self.decide(obs, budget)

    on_hand_end = acted = on_hand_start

    def decide(self, obs, budget):
        while True:
            pass
