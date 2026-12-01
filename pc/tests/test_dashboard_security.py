"""Part 7: password change, recovery code, unlock (needs FastAPI + httpx, skipped if they are not installed)."""
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from app.activity import ActivityLog  # noqa: E402
from app.credentials import CredentialStore, UnlockWatcher  # noqa: E402
from app.dashboard_backend.app import create_app  # noqa: E402
from app.dashboard_backend.auth import LoginLimiter  # noqa: E402
from app.dashboard_backend.settings import load_settings  # noqa: E402

PW = "open sesame 1"
NEW = "brand new pass 2"


def make(tmp_path, limiter=None):
    s = load_settings(tmp_path / "none.yaml", env={"HEYCOLE_DASHBOARD_PASSWORD": PW, "HEYCOLE_DASHBOARD_SECRET": "s" * 32})
    log = ActivityLog(tmp_path / "act.db")
    creds = CredentialStore(tmp_path / "cred.db")
    app = create_app(s, activity=log, commands_path=tmp_path / "c.db", credentials=creds, limiter=limiter)
    c = TestClient(app)
    token = c.post("/api/login", json={"password": PW}).json()["token"]
    return c, {"Authorization": f"Bearer {token}"}, creds, log


def test_everything_needs_the_login_token_except_recover(tmp_path):
    c, h, *_ = make(tmp_path)
    assert c.get("/api/security").status_code == 401
    assert c.post("/api/security/password", json={"current": PW, "new": NEW}).status_code == 401
    assert c.post("/api/security/recovery-code", json={"password": PW}).status_code == 401
    assert c.post("/api/security/unlock", json={"password": PW}).status_code == 401
    assert c.post("/api/login/recover", json={"code": "x", "new_password": NEW}).status_code == 401   # wrong code, not "login required"


def test_state_starts_on_the_startup_password(tmp_path):
    c, h, *_ = make(tmp_path)
    r = c.get("/api/security", headers=h).json()
    assert r["password"] == {"source": "startup", "updated_at": None}
    assert r["recovery_code"] == {"set": False, "created_at": None}
    assert r["min_password"] == 8


def test_change_password_then_only_the_new_one_logs_in(tmp_path):
    c, h, creds, log = make(tmp_path)
    r = c.post("/api/security/password", json={"current": PW, "new": NEW}, headers=h)
    assert r.status_code == 200 and r.json()["changed"] is True
    assert c.post("/api/login", json={"password": PW}).status_code == 401
    assert c.post("/api/login", json={"password": NEW}).status_code == 200
    assert c.get("/api/security", headers=h).json()["password"]["source"] == "saved"
    ev = log.recent(5, type="settings")
    assert ev[0]["data"]["change"] == "password"
    assert NEW not in str(ev) and PW not in str(ev)


def test_change_password_checks_the_current_one_and_the_new_one(tmp_path):
    c, h, *_ = make(tmp_path)
    r = c.post("/api/security/password", json={"current": "nope nope", "new": NEW}, headers=h)
    assert r.status_code == 403                                      # not 401: the login stays valid
    assert c.post("/api/security/password", json={"current": PW, "new": "short"}, headers=h).status_code == 400
    assert c.post("/api/security/password", json={"current": PW, "new": PW}, headers=h).status_code == 400
    assert c.post("/api/login", json={"password": PW}).status_code == 200      # nothing changed


def test_wrong_current_passwords_are_rate_limited(tmp_path):
    c, h, *_ = make(tmp_path, limiter=LoginLimiter(max_failures=3, window_s=60))
    for _ in range(3):
        assert c.post("/api/security/recovery-code", json={"password": "wrong wrong"}, headers=h).status_code == 403
    assert c.post("/api/security/recovery-code", json={"password": PW}, headers=h).status_code == 429


def test_recovery_code_is_shown_once_and_never_returned_again(tmp_path):
    c, h, creds, log = make(tmp_path)
    assert c.post("/api/security/recovery-code", json={"password": "wrong wrong"}, headers=h).status_code == 403
    r = c.post("/api/security/recovery-code", json={"password": PW}, headers=h)
    assert r.status_code == 200
    code = r.json()["code"]
    assert creds.check_recovery_code(code)
    state = c.get("/api/security", headers=h)
    assert state.json()["recovery_code"]["set"] is True and code not in state.text
    assert code not in str(log.recent(10))


def test_recover_signs_in_sets_the_password_and_uses_the_code_up(tmp_path):
    c, h, creds, log = make(tmp_path)
    code = c.post("/api/security/recovery-code", json={"password": PW}, headers=h).json()["code"]
    watcher = UnlockWatcher(creds)
    r = c.post("/api/login/recover", json={"code": code.lower(), "new_password": NEW})
    assert r.status_code == 200 and r.json()["recovery_code_used"] is True
    token = r.json()["token"]
    assert c.get("/api/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert c.post("/api/login", json={"password": NEW}).status_code == 200
    assert c.post("/api/login", json={"password": PW}).status_code == 401
    assert c.get("/api/security", headers={"Authorization": f"Bearer {token}"}).json()["recovery_code"]["set"] is False
    assert c.post("/api/login/recover", json={"code": code, "new_password": "another pass 3"}).status_code == 401
    assert watcher.requested()                                       # the voice loop is told to unlock too
    ev = log.recent(10, type="settings")
    assert any(e["data"]["change"] == "recovery_used" for e in ev) and code not in str(ev)


def test_recover_with_a_bad_new_password_keeps_the_code(tmp_path):
    c, h, creds, _ = make(tmp_path)
    code = c.post("/api/security/recovery-code", json={"password": PW}, headers=h).json()["code"]
    assert c.post("/api/login/recover", json={"code": code, "new_password": "short"}).status_code == 400
    assert creds.check_recovery_code(code)


def test_recover_is_rate_limited(tmp_path):
    c, *_ = make(tmp_path, limiter=LoginLimiter(max_failures=3, window_s=60))
    for _ in range(3):
        assert c.post("/api/login/recover", json={"code": "AAAA-BBBB-CCCC-DDDD-EEEE", "new_password": NEW}).status_code == 401
    assert c.post("/api/login/recover", json={"code": "AAAA-BBBB-CCCC-DDDD-EEEE", "new_password": NEW}).status_code == 429


def test_unlock_needs_the_password_and_tells_the_voice_loop(tmp_path):
    c, h, creds, log = make(tmp_path)
    watcher = UnlockWatcher(creds)
    assert c.post("/api/security/unlock", json={"password": "wrong wrong"}, headers=h).status_code == 403
    assert not watcher.requested()
    r = c.post("/api/security/unlock", json={"password": PW}, headers=h)
    assert r.status_code == 200 and r.json()["requested"] is True
    assert watcher.requested()
    assert log.recent(5, type="settings")[0]["data"]["change"] == "unlock"


def test_unknown_fields_are_refused(tmp_path):
    c, h, *_ = make(tmp_path)
    assert c.post("/api/security/password", json={"current": PW, "new": NEW, "extra": 1}, headers=h).status_code == 422
