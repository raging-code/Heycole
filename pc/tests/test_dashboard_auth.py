import pytest

from app.dashboard_backend.auth import (AuthError, LoginLimiter, TokenSigner, hash_password, verify_password)
from app.dashboard_backend.settings import load_settings


def test_password_roundtrip_and_wrong_password():
    h = hash_password("correct horse")
    assert verify_password("correct horse", h)
    assert not verify_password("wrong horse", h)
    assert "correct horse" not in h


def test_hashes_are_salted():
    assert hash_password("correct horse") != hash_password("correct horse")


def test_short_password_rejected():
    with pytest.raises(AuthError):
        hash_password("short")


def test_garbage_hash_never_verifies():
    for bad in ["", "x", "scrypt$1$2", "md5$a$b$c$d$e", "scrypt$x$y$z$q$w"]:
        assert not verify_password("anything", bad)


def test_token_roundtrip():
    s = TokenSigner(b"0123456789abcdef", ttl_s=60)
    assert s.verify(s.issue("owner"))["sub"] == "owner"


def test_token_expires():
    now = [1000.0]
    s = TokenSigner(b"0123456789abcdef", ttl_s=60, clock=lambda: now[0])
    t = s.issue()
    now[0] += 59
    s.verify(t)
    now[0] += 5
    with pytest.raises(AuthError):
        s.verify(t)


def test_tampered_or_foreign_token_rejected():
    a, b = TokenSigner(b"0123456789abcdef"), TokenSigner(b"fedcba9876543210")
    t = a.issue()
    body, sig = t.split(".")
    for bad in [body + "." + sig[:-2] + "AA", "x" + body + "." + sig, "", "nodots", "a.b.c", b.issue()]:
        with pytest.raises(AuthError):
            a.verify(bad)


def test_short_secret_rejected():
    with pytest.raises(AuthError):
        TokenSigner(b"short")


def test_limiter_blocks_after_max_and_recovers():
    now = [0.0]
    lim = LoginLimiter(max_failures=3, window_s=60, clock=lambda: now[0])
    for _ in range(3):
        assert not lim.blocked("ip")
        lim.record_failure("ip")
    assert lim.blocked("ip") and not lim.blocked("other")
    now[0] += 61
    assert not lim.blocked("ip")


def test_limiter_reset_on_success():
    lim = LoginLimiter(max_failures=2)
    lim.record_failure("ip"); lim.record_failure("ip")
    lim.reset("ip")
    assert not lim.blocked("ip")


def test_settings_use_env_password_and_secret(tmp_path):
    cfg = tmp_path / "s.yaml"
    cfg.write_text("dashboard:\n  host: 0.0.0.0\n  port: 9001\n  token_ttl_hours: 2\n")
    s = load_settings(cfg, env={"HEYCOLE_DASHBOARD_PASSWORD": "hunter2hunter2", "HEYCOLE_DASHBOARD_SECRET": "x" * 20})
    assert (s.host, s.port, s.token_ttl_s) == ("0.0.0.0", 9001, 7200)
    assert s.generated_password is None and s.secret == b"x" * 20
    assert verify_password("hunter2hunter2", s.password_hash)


def test_settings_generate_password_when_missing_or_weak(tmp_path):
    s = load_settings(tmp_path / "missing.yaml", env={"HEYCOLE_DASHBOARD_PASSWORD": "abc"})
    assert s.generated_password and len(s.generated_password) >= 8
    assert s.host == "127.0.0.1" and s.port == 8000
    assert verify_password(s.generated_password, s.password_hash)
    assert len(s.secret) >= 16
