import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from app.dashboard_backend.app import create_app  # noqa: E402
from app.dashboard_backend.auth import LoginLimiter  # noqa: E402
from app.dashboard_backend.settings import load_settings  # noqa: E402


def make(tmp_path, **kw):
    s = load_settings(tmp_path / "none.yaml", env={"HEYCOLE_DASHBOARD_PASSWORD": "open sesame 1",
                                                   "HEYCOLE_DASHBOARD_SECRET": "s" * 32})
    return TestClient(create_app(s, **kw))


def login(c, pw="open sesame 1"):
    return c.post("/api/login", json={"password": pw})


def test_health_needs_no_login(tmp_path):
    r = make(tmp_path).get("/api/health")
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_login_then_me(tmp_path):
    c = make(tmp_path)
    r = login(c)
    assert r.status_code == 200 and r.json()["expires_in"] > 0
    me = c.get("/api/me", headers={"Authorization": "Bearer " + r.json()["token"]})
    assert me.status_code == 200 and me.json()["user"] == "owner"


def test_wrong_password_is_401(tmp_path):
    assert login(make(tmp_path), "nope nope nope").status_code == 401


def test_me_without_or_with_bad_token_is_401(tmp_path):
    c = make(tmp_path)
    assert c.get("/api/me").status_code == 401
    assert c.get("/api/me", headers={"Authorization": "Bearer junk"}).status_code == 401
    assert c.get("/api/me", headers={"Authorization": "Basic abc"}).status_code == 401


def test_too_many_wrong_passwords_locks_out_even_the_right_one(tmp_path):
    c = make(tmp_path, limiter=LoginLimiter(max_failures=3))
    for _ in range(3):
        assert login(c, "bad bad bad").status_code == 401
    assert login(c, "bad bad bad").status_code == 429
    assert login(c).status_code == 429


def test_docs_pages_are_off(tmp_path):
    c = make(tmp_path)
    assert c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 404
