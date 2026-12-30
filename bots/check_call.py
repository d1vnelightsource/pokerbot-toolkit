"""Stage 1 strategy: check when possible, otherwise call. In special phases, whatever is harmless."""
from toolkit.actions import CALL, CHECK
from toolkit.strategy import Strategy


class CheckCall(Strategy):
    def decide(self, obs, budget):
        if "check" in obs.kinds:
            return CHECK
        if "call" in obs.kinds:
            return CALL
        return self.variant.default_special(obs, next(iter(obs.kinds)))
