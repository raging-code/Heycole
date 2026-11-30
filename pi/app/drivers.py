"""GPIO backends (Part 2).

GpioZeroDriver talks to real pins (gpiozero + lgpio, required on Pi 5).
MockDriver records state in memory for tests / development off-Pi.

A mock is NEVER used silently on a Pi: it is only selected when
HEYCOLE_GPIO_MOCK=1. If real GPIO init fails the service reports a fault
instead of pretending commands worked.
"""
from __future__ import annotations

import os
import threading

from .config import LED_NAMES, Settings


class MockDriver:
    is_mock = True

    def __init__(self, settings: Settings):
        self._leds = {n: False for n in LED_NAMES}
        self._buzzer_freq = None
        self._buzzer_on = False
        self.log = []  # (event, value) tuples, handy for tests
        self._lock = threading.Lock()

    def set_led(self, name, on):
        with self._lock:
            self._leds[name] = bool(on)
            self.log.append((name, bool(on)))

    def led_state(self, name):
        return self._leds[name]

    def buzzer_on(self, freq=None):
        with self._lock:
            self._buzzer_on, self._buzzer_freq = True, freq
            self.log.append(("buzzer", freq or True))

    def buzzer_off(self):
        with self._lock:
            self._buzzer_on, self._buzzer_freq = False, None
            self.log.append(("buzzer", False))

    @property
    def buzzer_active(self):
        return self._buzzer_on

    def close(self):
        pass


class GpioZeroDriver:
    is_mock = False

    def __init__(self, settings: Settings):
        from gpiozero import Device, DigitalOutputDevice, PWMOutputDevice

        try:  # Pi 5 needs the lgpio backend; gpiozero 2.x usually auto-picks it
            from gpiozero.pins.lgpio import LGPIOFactory

            Device.pin_factory = LGPIOFactory()
        except ImportError:
            pass

        self._settings = settings
        self._leds = {
            n: DigitalOutputDevice(pin, initial_value=False)
            for n, pin in settings.led_pins.items()
        }
        if settings.buzzer_type == "passive":
            self._buzzer = PWMOutputDevice(
                settings.buzzer_pin, initial_value=0, frequency=2000
            )
        else:
            self._buzzer = DigitalOutputDevice(settings.buzzer_pin, initial_value=False)

    def set_led(self, name, on):
        (self._leds[name].on if on else self._leds[name].off)()

    def led_state(self, name):
        return bool(self._leds[name].value)

    def buzzer_on(self, freq=None):
        if self._settings.buzzer_type == "passive":
            if freq:
                self._buzzer.frequency = max(100, int(freq))
            self._buzzer.value = 0.5  # 50% duty square wave
        else:
            self._buzzer.on()

    def buzzer_off(self):
        if self._settings.buzzer_type == "passive":
            self._buzzer.value = 0
        else:
            self._buzzer.off()

    @property
    def buzzer_active(self):
        return bool(self._buzzer.value)

    def close(self):
        for dev in (*self._leds.values(), self._buzzer):
            try:
                dev.off()
                dev.close()
            except Exception:
                pass


def make_driver(settings: Settings):
    if os.environ.get("HEYCOLE_GPIO_MOCK", "").lower() in ("1", "true", "yes"):
        return MockDriver(settings)
    return GpioZeroDriver(settings)
