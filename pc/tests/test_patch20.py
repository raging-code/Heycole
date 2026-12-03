import httpx

from app.asr.chain import Outcome, VoiceInput
from app.hardware_client import HardwareClient, LinkState
from app.verification import AttemptTracker, Band, VerificationResult


# ---------------------------------------------------------------- lock counts "not enrolled" too
def test_tracker_default_still_ignores_not_enrolled():
    t = AttemptTracker(3)
    for _ in range(5):
        t.record(VerificationResult(Band.NOT_ENROLLED, None, None))
    assert not t.locked


def test_three_unrecognised_voices_lock_even_when_nobody_is_enrolled():
    t = AttemptTracker(3, count_not_enrolled=True)
    for i in range(3):
        assert t.record(VerificationResult(Band.NOT_ENROLLED, None, None)) is (i == 2)
    assert t.locked
    t.record(VerificationResult(Band.VERY_LOW, None, None))        # unclear audio never counts
    assert t.consecutive_failures == 3
    t.reset()
    assert not t.locked


class _Cmd:
    class utterance:
        audio = None
        sample_rate = 16000


class _Verifier:
    def __init__(self, band):
        self.band = band

    def verify_utterance(self, utt):
        return VerificationResult(self.band, None if self.band is Band.NOT_ENROLLED else 0.1, None)


def test_voice_loop_reports_locked_on_the_third_unrecognised_voice():
    vi = VoiceInput(_Verifier(Band.NOT_ENROLLED), AttemptTracker(3, count_not_enrolled=True), None, [])
    kinds = [vi.process(_Cmd()).kind for _ in range(4)]
    assert kinds == [Outcome.NOT_ENROLLED, Outcome.NOT_ENROLLED, Outcome.LOCKED, Outcome.LOCKED]


def test_voice_loop_locks_on_a_clear_stranger_voice_too():
    vi = VoiceInput(_Verifier(Band.FAILED), AttemptTracker(3), None, [])
    kinds = [vi.process(_Cmd()).kind for _ in range(3)]
    assert kinds == [Outcome.REJECTED, Outcome.REJECTED, Outcome.LOCKED]


# ---------------------------------------------------------------- steadier Pi link
def _client(handler, **kw):
    return HardwareClient("pi.test", transport=httpx.MockTransport(handler), backoff_seconds=0, **kw)


async def test_probe_retries_once_so_a_closed_connection_is_not_an_outage():
    n = {"i": 0}

    def h(req):
        n["i"] += 1
        if n["i"] == 1:
            raise httpx.ReadError("connection closed by the Pi")
        return httpx.Response(200, json={"status": "ok"})

    changes = []
    async with _client(h, probe_attempts=2) as c:
        c.on_state_change(lambda o, new: changes.append(new))
        assert await c.health() is True
    assert changes == [LinkState.CONNECTED]                          # never PI_UNREACHABLE


async def test_connected_link_survives_one_failed_probe_but_not_two():
    up = {"v": True}

    def h(req):
        if not up["v"]:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json={"status": "ok"})

    async with _client(h, probe_failures_before_down=2) as c:
        assert await c.health() is True and c.link_state == LinkState.CONNECTED
        up["v"] = False
        assert await c.health() is False and c.link_state == LinkState.CONNECTED     # one blip: still connected
        assert await c.health() is False and c.link_state == LinkState.PI_UNREACHABLE  # two in a row: down
        up["v"] = True
        assert await c.health() is True and c.link_state == LinkState.CONNECTED


async def test_defaults_are_unchanged_one_failed_probe_means_unreachable():
    def h(req):
        raise httpx.ConnectError("down")

    async with _client(h) as c:
        assert await c.health() is False and c.link_state == LinkState.PI_UNREACHABLE


async def test_a_failed_command_still_marks_the_pi_unreachable_at_once():
    def h(req):
        raise httpx.ConnectError("down")

    async with _client(h, retry_attempts=1, probe_failures_before_down=5) as c:
        r = await c.send({"device": "buzzer", "action": "beep"})
    assert not r.ok and r.link_state == LinkState.PI_UNREACHABLE
