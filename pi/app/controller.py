"""Executes allowlisted hardware actions (Part 2).

Rules enforced here:
  * Only (device, action) pairs in allowlist.ALLOWLIST are executed.
  * Every timed behaviour (blink, beep, siren) runs in a cancellable task.
  * The buzzer ALWAYS auto-stops after buzzer.max_duration_seconds.
  * Blinking auto-stops after blink.max_duration_seconds.
  * A request may carry duration_seconds ("siren for 3 seconds"). It is honoured exactly, but never
    beyond the safety limits above (the result says when it was shortened).
  * safe_off() turns everything off and is called on boot/shutdown/fault.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass

from .allowlist import ALLOWLIST
from .config import LED_NAMES, Settings


class ActionRejected(ValueError):
    pass


# Actions that accept duration_seconds. Anything else with a duration is rejected.
TIMED_ACTIONS = {
    "led_1": frozenset(["on", "blink"]),
    "led_2": frozenset(["on", "blink"]),
    "led_3": frozenset(["on", "blink"]),
    "all_leds": frozenset(["all_on", "blink_all"]),
    "buzzer": frozenset(["beep", "repeated_beep", "siren"]),
}
# These always stop by themselves, so with no duration they run for the safety limit.
_ALWAYS_BOUNDED = frozenset(["blink", "blink_all", "siren"])


@dataclass(frozen=True)
class Outcome:
    state: dict
    duration_seconds: float | None = None   # how long a timed action really runs (None = not timed)
    clamped: bool = False                   # True when the request was longer than the safety limit


class _Task:
    def __init__(self, target):
        self.stop = threading.Event()
        self.thread = threading.Thread(target=target, args=(self.stop,), daemon=True)

    def cancel(self):
        self.stop.set()
        if self.thread is not threading.current_thread():
            self.thread.join(timeout=2)

    @property
    def running(self):
        return self.thread.is_alive()


class HardwareController:
    def __init__(self, driver, settings: Settings):
        self._d = driver
        self._s = settings
        self._lock = threading.Lock()   # serialises execute()
        self._io = threading.Lock()     # guards driver calls only (never held while joining)
        self._tasks = {}
        self.safe_off()

    # ---- validation ----------------------------------------------------
    @staticmethod
    def validate(device, action, duration=None):
        if device not in ALLOWLIST:
            raise ActionRejected(f"Unknown device: {device!r}")
        if action not in ALLOWLIST[device]:
            raise ActionRejected(f"Action {action!r} is not allowed for {device!r}")
        if duration is not None:
            if action not in TIMED_ACTIONS.get(device, ()):
                raise ActionRejected(f"Action {action!r} on {device!r} does not take a duration")
            if (isinstance(duration, bool) or not isinstance(duration, (int, float))
                    or not math.isfinite(duration) or duration <= 0):
                raise ActionRejected("duration_seconds must be a positive number")

    # ---- public API ----------------------------------------------------
    def execute(self, device, action, duration=None):
        return self.execute_ex(device, action, duration).state

    def execute_ex(self, device, action, duration=None) -> Outcome:
        """Like execute(), but also reports how long a timed action will really run."""
        self.validate(device, action, duration)
        with self._lock:
            seconds, clamped = self._effective(device, action, duration)
            if device in LED_NAMES:
                self._led_action(device, action, seconds)
            elif device == "all_leds":
                self._all_led_action(action, seconds)
            else:
                self._buzzer_action(action, seconds)
        return Outcome(self.state(), seconds, clamped)

    def _effective(self, device, action, duration):
        """(seconds the action runs, whether the request was shortened). seconds None = not timed."""
        cap = self._s.buzzer_max_seconds if device == "buzzer" else self._s.max_blink_seconds
        if duration is None:
            return (cap, False) if action in _ALWAYS_BOUNDED else (None, False)
        return min(float(duration), cap), float(duration) > cap

    def safe_off(self):
        with self._lock:
            for key in list(self._tasks):
                self._cancel(key)
            self._all_leds_set(False)
            self._buzzer_set(False)

    def state(self):
        return {
            "leds": {n: self._d.led_state(n) for n in LED_NAMES},
            "buzzer_active": self._d.buzzer_active,
            "tasks": sorted(k for k, t in self._tasks.items() if t.running),
        }

    def close(self):
        self.safe_off()
        self._d.close()

    # ---- helpers -------------------------------------------------------
    def _led_set(self, name, on):
        with self._io:
            self._d.set_led(name, on)

    def _all_leds_set(self, on):
        for n in LED_NAMES:
            self._led_set(n, on)

    def _buzzer_set(self, on, freq=None):
        with self._io:
            (self._d.buzzer_on(freq) if on else self._d.buzzer_off())

    def _cancel(self, key):
        task = self._tasks.pop(key, None)
        if task:
            task.cancel()
            return True
        return False

    def _start(self, key, target):
        self._cancel(key)
        task = _Task(target)
        self._tasks[key] = task
        task.thread.start()

    # ---- LEDs ----------------------------------------------------------
    # Task keys: "<led>" = blinking, "<led>:hold" = lit for a set time, then off.
    #            "all_leds" / "all_leds:hold" = the same for the whole group.
    def _led_action(self, name, action, seconds=None):
        if self._cancel("all_leds"):
            self._all_leds_set(False)  # group blink left LEDs in unknown state
        self._cancel(name)
        self._cancel(f"{name}:hold")
        if action == "on":
            self._led_set(name, True)
            if seconds:
                self._start(f"{name}:hold", lambda stop: self._hold([name], stop, seconds))
        elif action == "off":
            self._led_set(name, False)
        elif action == "toggle":
            self._led_set(name, not self._d.led_state(name))
        elif action == "blink":
            self._start(name, lambda stop: self._blink([name], stop, seconds))

    def _all_led_action(self, action, seconds=None):
        for n in (*LED_NAMES, "all_leds"):
            self._cancel(n)
            self._cancel(f"{n}:hold")
        if action == "all_on":
            self._all_leds_set(True)
            if seconds:
                self._start("all_leds:hold", lambda stop: self._hold(list(LED_NAMES), stop, seconds))
        elif action == "all_off":
            self._all_leds_set(False)
        elif action == "blink_all":
            self._start("all_leds", lambda stop: self._blink(list(LED_NAMES), stop, seconds))

    def _hold(self, names, stop, seconds):
        """LEDs are already on: switch them off after `seconds` unless a newer command cancels this."""
        if not stop.wait(seconds):
            for n in names:
                self._led_set(n, False)

    def _blink(self, names, stop, seconds=None):
        seconds = self._s.max_blink_seconds if seconds is None else seconds
        deadline = time.monotonic() + seconds
        on = True
        while not stop.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            for n in names:
                self._led_set(n, on)
            on = not on
            # never sleep past the deadline: this is what made a 10 s blink run long
            stop.wait(min(self._s.blink_interval_seconds, remaining))
        for n in names:
            self._led_set(n, False)

    # ---- Buzzer --------------------------------------------------------
    def _buzzer_action(self, action, seconds=None):
        if action == "stop":
            self._cancel("buzzer")
            self._buzzer_set(False)
        elif action == "beep":
            if seconds:   # "beep for 3 seconds" = one continuous tone for that long
                self._start("buzzer", lambda stop: self._tone(seconds, stop))
            else:
                self._start("buzzer", lambda stop: self._beeps(1, stop))
        elif action == "repeated_beep":
            if seconds:   # keep beeping until the time is up
                self._start("buzzer", lambda stop: self._beeps(None, stop, seconds=seconds))
            else:
                self._start("buzzer", lambda stop: self._beeps(3, stop))
        elif action == "siren":
            self._start("buzzer", lambda stop: self._siren(stop, seconds))

    def _tone(self, seconds, stop):
        try:
            self._buzzer_set(True, 2000)
            stop.wait(seconds)
        finally:
            self._buzzer_set(False)

    def _beeps(self, count, stop, on_s=0.2, off_s=0.2, seconds=None):
        """`count` beeps (None = keep going), never past `seconds` (default: the buzzer safety limit)."""
        deadline = time.monotonic() + (self._s.buzzer_max_seconds if seconds is None else seconds)
        try:
            done = 0
            while (count is None or done < count) and not stop.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._buzzer_set(True, 2000)
                stop.wait(min(on_s, remaining))
                self._buzzer_set(False)
                stop.wait(max(0.0, min(off_s, deadline - time.monotonic())))
                done += 1
        finally:
            self._buzzer_set(False)

    def _siren(self, stop, seconds=None):
        deadline = time.monotonic() + (self._s.buzzer_max_seconds if seconds is None else seconds)
        lo, hi, step = 600, 1400, 100
        freq, direction = lo, step
        try:
            while not stop.is_set() and time.monotonic() < deadline:
                self._buzzer_set(True, freq)
                freq += direction
                if freq >= hi or freq <= lo:
                    direction = -direction
                stop.wait(min(0.03, max(0.0, deadline - time.monotonic())))
        finally:
            self._buzzer_set(False)  # auto-stop guarantee
