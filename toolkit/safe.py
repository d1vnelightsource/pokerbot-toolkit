"""SafeBot: the wrapper that every decision goes through.

Order for each decision: observe, budget, run the strategy under a hard timer,
make the answer legal, encode it. If any step fails: check if legal, else fold.
"""
import json
import time
import traceback

from toolkit.actions import CALL, CHECK, FOLD, Action, raise_to, whole_chips
from toolkit.clock import Level, MatchClock
from toolkit.endgame import lead_is_safe
from toolkit.guard import HardTimeout, HardTimer


def safe_default(obs, variant):
    """Check if legal, else fold. In a special phase, the variant's harmless action."""
    if "check" in obs.kinds:
        return CHECK
    for kind in variant.special_classes:
        if kind in obs.kinds:
            return variant.default_special(obs, kind)
    return FOLD


def legalise(obs, action, variant, limits):
    """Turn any strategy output into a legal action.

    Returns (action, status): "ok" if untouched, "repaired" if adjusted with the
    same intent, "fallback" if it was unusable. A repair never puts in more chips
    than the strategy asked for, except rounding a small bet up by at most one
    big blind to reach the minimum.
    """
    if not isinstance(action, Action) or not isinstance(action.kind, str):
        return safe_default(obs, variant), "fallback"

    if action.kind == "raise":
        return _legalise_raise(obs, action.value, variant, limits)

    if action.kind not in obs.kinds:
        return safe_default(obs, variant), "fallback"

    if action.kind in variant.special_classes:
        try:
            fixed = variant.fix_special(obs, action)
        except Exception:
            fixed = None
        if fixed is None:
            return safe_default(obs, variant), "fallback"
        return fixed, "ok" if fixed == action else "repaired"

    return Action(action.kind), "ok"


def _legalise_raise(obs, amount, variant, limits):
    wanted = whole_chips(amount)
    if wanted is None:
        return safe_default(obs, variant), "fallback"

    if "raise" in obs.kinds:
        if obs.raise_min <= wanted <= obs.raise_max:
            return raise_to(wanted), "ok" if wanted == amount else "repaired"
        if wanted > obs.raise_max:
            return raise_to(obs.raise_max), "repaired"
        if wanted > obs.opp_wager and obs.raise_min - wanted <= limits.big_blind:
            return raise_to(obs.raise_min), "repaired"

    # Can't raise by that much. Call only if the strategy offered at least the price.
    if "call" in obs.kinds and wanted >= obs.opp_wager:
        return CALL, "repaired"
    if "check" in obs.kinds and wanted > 0:
        return CHECK, "repaired"
    return safe_default(obs, variant), "fallback"


class SafeBot:
    """Implements the organisers' three callbacks around a Strategy."""

    MAX_TRACES = 5      # tracebacks printed to the bot log per match

    def __init__(self, strategy, variant, pk_actions, limits, now=time.perf_counter, timer=None):
        self.strategy = strategy
        self.variant = variant
        self.pk = pk_actions
        self.limits = limits
        self.now = now
        self.clock = MatchClock(limits, now)
        self.timer = timer if timer is not None else HardTimer()
        self.stats = {
            "decisions": 0, "ok": 0, "repaired": 0, "fallback": 0,
            "errors": 0, "hard_stops": 0, "rested": 0, "wrapper_errors": 0, "locked": 0,
            "level_full": 0, "level_reduced": 0, "level_minimal": 0, "level_simple": 0, "level_fallback": 0,
            "slowest_ms": 0.0, "used_s": 0.0, "own_s": 0.0,
        }
        self._reported = False
        self._stops_in_row = 0
        self._rest_until = 0        # hand number at which the strategy may run again
        self._rest_len = limits.breaker_hands

    # --- callbacks from the organisers' runner -------------------------------
    def on_hand_start(self, game_info, current_state):
        self._notify("on_hand_start", game_info, current_state)

    def on_hand_end(self, game_info, current_state):
        self._notify("on_hand_end", game_info, current_state)
        if game_info.round_num >= self.limits.hands:
            self.report()

    def get_move(self, game_info, current_state):
        started = self.now()
        self.stats["decisions"] += 1
        try:
            move = self._decide(game_info, current_state)
        except BaseException as exc:
            self._error("wrapper_errors", exc)
            self.stats["fallback"] += 1
            move = self._last_resort(current_state)
        self._finish(started)
        return move

    # --- internals -----------------------------------------------------------
    def _decide(self, info, state):
        obs = self.variant.observe(info, state)
        if self.limits.ranking_by_wins and lead_is_safe(obs, self.limits):
            self.stats["locked"] += 1
            return self._encode(safe_default(obs, self.variant))
        ran, action = self._run(self.strategy.decide, obs, count_level=True)
        action, status = legalise(obs, action if ran else None, self.variant, self.limits)
        self.stats[status] += 1
        self._tell(obs, action)
        return self._encode(action)

    def _notify(self, name, info, state):
        started = self.now()
        try:
            obs = self.variant.observe(info, state)
            self._run(getattr(self.strategy, name), obs)
        except BaseException as exc:
            self._error("wrapper_errors", exc)
        self._finish(started)

    def _run(self, fn, obs, count_level=False):
        """Run one strategy callback. Returns (finished, result)."""
        self.clock.sync(obs.time_bank)
        budget = self.clock.budget(obs.hands_left)
        if count_level:
            self.stats["level_" + budget.level.name.lower()] += 1
        if budget.level == Level.FALLBACK:
            return False, None
        if obs.hand_num < self._rest_until:
            self.stats["rested"] += 1
            return False, None
        try:
            result = self.timer.call(fn, (obs, budget), budget.hard_s)
        except HardTimeout:
            self.stats["hard_stops"] += 1
            self._stops_in_row += 1
            if self._stops_in_row >= self.limits.breaker_after:
                self._rest_until = obs.hand_num + self._rest_len
                self._rest_len *= 2
                self._stops_in_row = 0
            return False, None
        except BaseException as exc:
            self._error("errors", exc)
            return False, None
        self._stops_in_row = 0
        return True, result

    def _tell(self, obs, action):
        """Report the action really played, so the strategy's picture of the hand stays true.

        A success here does not reset the count of hangs: `decide` may still be stuck.
        """
        budget = self.clock.budget(obs.hands_left)
        if budget.level == Level.FALLBACK or obs.hand_num < self._rest_until:
            return
        try:
            self.timer.call(self.strategy.acted, (obs, action), min(budget.hard_s, self.limits.hard_floor_s))
        except HardTimeout:
            self.stats["hard_stops"] += 1
        except BaseException as exc:
            self._error("errors", exc)

    def _encode(self, action):
        cls = getattr(self.pk, self.variant.classes[action.kind])
        return cls() if action.value is None else cls(action.value)

    def _last_resort(self, state):
        """Reached only if the wrapper itself failed. Uses as little as possible."""
        try:
            kinds = self.variant.kinds(state)
            if "check" in kinds:
                return self.pk.ActionCheck()
            for kind in self.variant.special_classes:
                if kind in kinds:
                    return self._encode(self.variant.default_special(state, kind))
        except BaseException as exc:
            self._error("wrapper_errors", exc)
        return self.pk.ActionFold()

    def _finish(self, started):
        spent = self.now() - started
        self.clock.charge(spent)
        self.stats["slowest_ms"] = max(self.stats["slowest_ms"], spent * 1000)

    def _error(self, counter, exc):
        self.stats[counter] += 1
        if self.stats["errors"] + self.stats["wrapper_errors"] <= self.MAX_TRACES:
            try:
                print("".join(traceback.format_exception(exc, limit=-4)), flush=True)
            except Exception:
                pass

    def report(self):
        """One line for our test tools. The engine saves it in the bot's .plog file."""
        if self._reported:
            return
        self._reported = True
        try:
            self.stats["used_s"] = round(self.clock.used, 4)
            self.stats["own_s"] = round(self.clock.own, 4)      # the part inside our own code
            self.stats["slowest_ms"] = round(self.stats["slowest_ms"], 3)
            print("SAFEBOT " + json.dumps(self.stats), flush=True)
        except Exception:
            pass
