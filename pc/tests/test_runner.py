import asyncio
import json

import httpx

from app.hardware_client import HardwareClient
from app.interpreter import interpret
from app.interpreter.config import InterpreterConfig
from app.interpreter.runner import run_turn, status_reply

CFG = InterpreterConfig()
STATE = {"leds": {"led_1": True, "led_2": True, "led_3": False}, "buzzer_active": False, "tasks": []}


class Pi:
    def __init__(self, handler=None):
        self.requests = []
        self.handler = handler or self._default
        self.transport = httpx.MockTransport(self._h)

    def _default(self, req):
        if req.method == "GET" and req.url.path == "/state":
            return httpx.Response(200, json=STATE)
        body = json.loads(req.content)
        return httpx.Response(200, json={"accepted": True, "device": body["device"], "action": body["action"], "state": STATE})

    def _h(self, req):
        self.requests.append(req)
        return self.handler(req)

    def client(self):
        return HardwareClient("pi.test", backoff_seconds=0, retry_attempts=1, transport=self.transport)


def run(text, pi):
    async def go():
        async with pi.client() as c:
            return await run_turn(interpret(text, CFG), c, CFG)
    return asyncio.run(go())


def test_action_is_sent_and_confirmed():
    pi = Pi()
    assert run("turn on the red light", pi) == "Red light on."
    assert [json.loads(r.content) for r in pi.requests] == [{"device": "led_1", "action": "on"}]


def test_several_actions_are_all_sent():
    pi = Pi()
    run("turn on the red light and beep", pi)
    assert [json.loads(r.content)["device"] for r in pi.requests] == ["led_1", "buzzer"]


def test_duration_is_sent_to_the_pi():
    pi = Pi()
    assert run("turn on the siren for 3 seconds", pi) == "Siren on for 3 seconds."
    assert run("please blink all led for 10 seconds", pi) == "All lights blinking for 10 seconds."
    assert [json.loads(r.content) for r in pi.requests] == [
        {"device": "buzzer", "action": "siren", "duration_seconds": 3.0},
        {"device": "all_leds", "action": "blink_all", "duration_seconds": 10.0},
    ]


def test_pi_safety_limit_is_spoken_not_hidden():
    def limited(req):
        return httpx.Response(200, json={"accepted": True, "state": STATE, "duration_seconds": 10.0, "clamped": True})
    reply = run("turn on the siren for 30 seconds", Pi(limited))
    assert reply.startswith("Siren on for 30 seconds.") and "safety limit is 10 seconds" in reply


def test_status_question_reads_state_and_sends_no_action():
    pi = Pi()
    assert run("is the red light on", pi) == "Red light and green light are on."
    assert [(r.method, r.url.path) for r in pi.requests] == [("GET", "/state")]


def test_ambiguous_and_unknown_send_nothing():
    pi = Pi()
    assert run("turn on the light", pi) == "Which light? red, green or yellow?"
    assert "Sorry" in run("open the door", pi)
    assert pi.requests == []


def test_unreachable_pi_is_spoken_not_confirmed():
    def down(req):
        raise httpx.ConnectError("down")
    assert run("turn on the red light", Pi(down)) == "I can't reach the hardware controller right now."
    assert run("which lights are on", Pi(down)) == "I can't reach the hardware controller right now."


def test_failure_stops_remaining_actions():
    pi = Pi(lambda req: httpx.Response(503, json={"detail": "fault"}))
    reply = run("turn on the red light and beep", pi)
    assert "fault" in reply and len(pi.requests) == 1


def test_status_wording():
    off = {"leds": {"led_1": False, "led_2": False, "led_3": False}, "buzzer_active": False, "tasks": []}
    assert status_reply(off, CFG) == "Everything is off."
    blink = {"leds": {"led_1": False, "led_2": True, "led_3": False}, "buzzer_active": True, "tasks": ["led_2", "buzzer"]}
    assert status_reply(blink, CFG) == "Green light is blinking. The buzzer is sounding."
