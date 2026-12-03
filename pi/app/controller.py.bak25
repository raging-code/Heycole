"""Executes allowlisted hardware actions (Part 2).

Rules enforced here:
  * Only (device, action) pairs in allowlist.ALLOWLIST are executed.
  * Every timed behaviour (blink, beep, siren) runs in a cancellable task.
  * The buzzer ALWAYS auto-stops after buzzer.max_duration_seconds.
  * Blinking auto-stops after blink.max_duration_seconds.
  * safe_off() turns everything off and is called on boot/shutdown/fault.
"""
from __future__ import annotations

import threading
import time

from .allowlist import ALLOWLIST
from .config import LED_NAMES, Settings


class ActionRejected(ValueError):
    pass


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
    def validate(device, action):
        if device not in ALLOWLIST:
            raise ActionRejected(f"Unknown device: {device!r}")
        if action not in ALLOWLIST[device]:
            raise ActionRejected(f"Action {action!r} is not allowed for {device!r}")

    # ---- public API ----------------------------------------------------
    def execute(self, device, action):
        self.validate(device, action)
        with self._lock:
            if device in LED_NAMES:
                self._led_action(device, action)
            elif device == "all_leds":
                self._all_led_action(action)
            else:
                self._buzzer_action(action)
        return self.state()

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
    def _led_action(self, name, action):
        if self._cancel("all_leds"):
            self._all_leds_set(False)  # group blink left LEDs in unknown state
        self._cancel(name)
        if action == "on":
            self._led_set(name, True)
        elif action == "off":
            self._led_set(name, False)
        elif action == "toggle":
            self._led_set(name, not self._d.led_state(name))
        elif action == "blink":
            self._start(name, lambda stop: self._blink([name], stop))

    def _all_led_action(self, action):
        for n in (*LED_NAMES, "all_leds"):
            self._cancel(n)
        if action == "all_on":
            self._all_leds_set(True)
        elif action == "all_off":
            self._all_leds_set(False)
        elif action == "blink_all":
            self._start("all_leds", lambda stop: self._blink(list(LED_NAMES), stop))

    def _blink(self, names, stop):
        deadline = time.monotonic() + self._s.max_blink_seconds
        on = True
        while not stop.is_set() and time.monotonic() < deadline:
            for n in names:
                self._led_set(n, on)
            on = not on
            stop.wait(self._s.blink_interval_seconds)
        for n in names:
            self._led_set(n, False)

    # ---- Buzzer --------------------------------------------------------
    def _buzzer_action(self, action):
        if action == "stop":
            self._cancel("buzzer")
            self._buzzer_set(False)
        elif action == "beep":
            self._start("buzzer", lambda stop: self._beeps(1, stop))
        elif action == "repeated_beep":
            self._start("buzzer", lambda stop: self._beeps(3, stop))
        elif action == "siren":
            self._start("buzzer", self._siren)

    def _beeps(self, count, stop, on_s=0.2, off_s=0.2):
        deadline = time.monotonic() + self._s.buzzer_max_seconds
        try:
            for _ in range(count):
                if stop.is_set() or time.monotonic() >= deadline:
                    break
                self._buzzer_set(True, 2000)
                stop.wait(on_s)
                self._buzzer_set(False)
                stop.wait(off_s)
        finally:
            self._buzzer_set(False)

    def _siren(self, stop):
        deadline = time.monotonic() + self._s.buzzer_max_seconds
        lo, hi, step = 600, 1400, 100
        freq, direction = lo, step
        try:
            while not stop.is_set() and time.monotonic() < deadline:
                self._buzzer_set(True, freq)
                freq += direction
                if freq >= hi or freq <= lo:
                    direction = -direction
                stop.wait(0.03)
        finally:
            self._buzzer_set(False)  # auto-stop guarantee
