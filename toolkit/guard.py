"""Hard stop for a calculation that ignores its deadline."""
import signal
import sys
import threading


class HardTimeout(BaseException):
    """Derives from BaseException so `except Exception` in a strategy can't swallow it."""


class HardTimer:
    """Runs a function and interrupts it after a set time.

    Uses the operating system's interval timer, which exists on Linux and macOS
    but not on Windows. Without it, `call` runs unguarded and only the strategy's
    own deadline checks apply. It also can't interrupt one long call into
    compiled code (numpy, eval7), so those must be made in small batches.
    """

    REPEAT_S = 0.005    # fire again if something swallowed the first interrupt

    def __init__(self, enabled=True):
        self.available = bool(
            enabled and hasattr(signal, "setitimer")
            and threading.current_thread() is threading.main_thread())
        self._guard = None

    def _on_alarm(self, _signum, frame):
        # Raise only when the interrupted code is running inside call(). A late
        # alarm can therefore never hit the wrapper or the organisers' code.
        guard = self._guard
        while guard is not None and frame is not None:
            if frame.f_back is guard:
                raise HardTimeout()
            frame = frame.f_back

    def call(self, fn, args, seconds):
        if not self.available:
            return fn(*args)
        signal.signal(signal.SIGALRM, self._on_alarm)
        self._guard = sys._getframe()
        try:
            signal.setitimer(signal.ITIMER_REAL, max(seconds, 1e-6), self.REPEAT_S)
            return fn(*args)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0.0)
            self._guard = None
