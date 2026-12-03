import json

import pytest

from app.asr.chain import Outcome, VoiceInput
from app.credentials import CredentialStore, UnlockWatcher
from app.credentials.lock import LockState
from app.verification import AttemptTracker, Band, VerificationResult


# ---------------------------------------------------------------- the lock file
def test_lock_file_roundtrip_and_no_file_for_not_locked(tmp_path):
    lock = LockState.beside(tmp_path / "credentials.db")
    assert lock.path.name == "lock_state.json"
    lock.set(False)
    assert not lock.path.exists() and not lock.is_locked()
    lock.set(True)
    assert lock.is_locked() and lock.read()["since"] is not None
    lock.set(False)
    assert not lock.is_locked() and json.loads(lock.path.read_text())["locked"] is False


def test_damaged_lock_file_means_not_locked(tmp_path):
    lock = LockState(tmp_path / "lock_state.json")
    lock.path.write_text("{ not json")
    assert not lock.is_locked()


# ---------------------------------------------------------------- strict lock: only the password unlocks
def test_default_tracker_still_unlocks_with_the_owner_voice():
    t = AttemptTracker(3)
    for _ in range(3):
        t.record(VerificationResult(Band.FAILED, 0.1, None))
    assert t.locked
    t.record(VerificationResult(Band.ACCEPTED, 0.9, None))
    assert not t.locked


def test_strict_tracker_ignores_the_owner_voice_until_reset():
    t = AttemptTracker(3, voice_unlocks=False)
    for _ in range(3):
        t.record(VerificationResult(Band.FAILED, 0.1, None))
    assert t.locked
    assert t.record(VerificationResult(Band.ACCEPTED, 0.9, None)) is True
    assert t.locked
    t.reset()
    assert not t.locked


class _Cmd:
    class utterance:
        audio = None
        sample_rate = 16000


class _Verifier:
    def __init__(self, bands):
        self.bands = list(bands)

    def verify_utterance(self, utt):
        b = self.bands.pop(0)
        return VerificationResult(b, 0.9 if b is Band.ACCEPTED else 0.1, None)


def test_owner_voice_gets_no_command_through_while_locked():
    bands = [Band.FAILED] * 3 + [Band.ACCEPTED]
    vi = VoiceInput(_Verifier(bands), AttemptTracker(3, voice_unlocks=False), None, [])
    kinds = [vi.process(_Cmd()).kind for _ in range(4)]
    assert kinds == [Outcome.REJECTED, Outcome.REJECTED, Outcome.LOCKED, Outcome.LOCKED]


# ---------------------------------------------------------------- dashboard server
pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from app.activity import ActivityLog  # noqa: E402
from app.dashboard_backend.app import create_app  # noqa: E402
from app.dashboard_backend.settings import load_settings  # noqa: E402

PW = "open sesame 1"


def make(tmp_path):
    s = load_settings(tmp_path / "none.yaml", env={"HEYCOLE_DASHBOARD_PASSWORD": PW, "HEYCOLE_DASHBOARD_SECRET": "s" * 32})
    creds = CredentialStore(tmp_path / "cred.db")
    app = create_app(s, activity=ActivityLog(tmp_path / "act.db"), commands_path=tmp_path / "c.db", credentials=creds)
    c = TestClient(app)
    token = c.post("/api/login", json={"password": PW}).json()["token"]
    return c, {"Authorization": f"Bearer {token}"}, creds, LockState.beside(creds.path)


def test_not_locked_everything_works_and_lock_status_is_public(tmp_path):
    c, h, creds, lock = make(tmp_path)
    assert c.get("/api/lock").json()["locked"] is False
    assert c.get("/api/commands", headers=h).status_code == 200


def test_locked_blocks_the_api_but_not_the_lock_screen_or_login(tmp_path):
    c, h, creds, lock = make(tmp_path)
    lock.set(True)
    assert c.get("/api/lock").json()["locked"] is True                      # no login needed
    for path in ("/api/commands", "/api/status", "/api/security", "/api/hardware", "/api/ptt"):
        r = c.get(path, headers=h)
        assert r.status_code == 423, path
    assert c.post("/api/hardware/safe-off", headers=h).status_code == 423
    assert c.get("/api/health").status_code == 200
    assert c.post("/api/login", json={"password": PW}).status_code == 200
    assert c.get("/").status_code != 423                                     # the page itself still loads


def test_wrong_password_does_not_unlock_right_password_does(tmp_path):
    c, h, creds, lock = make(tmp_path)
    lock.set(True)
    watcher = UnlockWatcher(creds)
    assert c.post("/api/lock/unlock", json={"password": "nope nope nope"}).status_code == 403
    assert lock.is_locked() and not watcher.requested()
    r = c.post("/api/lock/unlock", json={"password": PW})                    # no login token needed
    assert r.status_code == 200 and r.json() == {"locked": False}
    assert not lock.is_locked()
    assert watcher.requested()                                               # the voice loop is told too
    assert c.get("/api/commands", headers=h).status_code == 200


def test_the_old_unlock_card_and_recovery_open_the_screen_too(tmp_path):
    c, h, creds, lock = make(tmp_path)
    lock.set(True)
    assert c.post("/api/security/unlock", headers=h, json={"password": PW}).status_code == 200
    assert not lock.is_locked()


def test_too_many_wrong_passwords_are_limited(tmp_path):
    c, h, creds, lock = make(tmp_path)
    lock.set(True)
    codes = [c.post("/api/lock/unlock", json={"password": "wrong wrong"}).status_code for _ in range(8)]
    assert codes[0] == 403 and codes[-1] == 429
    assert lock.is_locked()
