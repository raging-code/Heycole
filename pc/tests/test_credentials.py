"""Part 7: admin password + offline recovery code store (standard library only, no server needed)."""
import os

import pytest

from app.credentials import (CODE_LENGTH, CredentialError, CredentialStore, UnlockWatcher, normalize_code)
from app.credentials.store import default_path


def store(tmp_path):
    return CredentialStore(tmp_path / "data" / "credentials.db")


def test_reading_never_creates_the_file(tmp_path):
    s = store(tmp_path)
    assert not s.has_password() and not s.has_recovery_code()
    assert not s.check_password("anything") and not s.check_recovery_code("AAAA-BBBB-CCCC-DDDD-EEEE")
    assert s.latest_unlock_id() == 0
    assert not (tmp_path / "data").exists()


def test_password_roundtrip_and_rules(tmp_path):
    s = store(tmp_path)
    s.set_password("correct horse")
    assert s.has_password() and s.check_password("correct horse") and not s.check_password("wrong horse")
    for bad in ["short", "x" * 201, "         ", 123]:
        with pytest.raises(CredentialError):
            s.set_password(bad)
    assert s.check_password("correct horse")                        # a refused change changes nothing
    raw = (tmp_path / "data" / "credentials.db").read_bytes()
    assert b"correct horse" not in raw                              # only a hash is stored


def test_recovery_code_shape_and_matching(tmp_path):
    s = store(tmp_path)
    code = s.new_recovery_code()
    assert len(normalize_code(code)) == CODE_LENGTH and code.count("-") == 4
    assert not set(normalize_code(code)) & set("IO01")             # no look-alike characters
    assert s.check_recovery_code(code.lower()) and s.check_recovery_code(code.replace("-", " "))
    assert not s.check_recovery_code("") and not s.check_recovery_code("AAAA-BBBB")
    raw = (tmp_path / "data" / "credentials.db").read_bytes()
    assert normalize_code(code).encode() not in raw


def test_a_new_code_replaces_the_old_one(tmp_path):
    s = store(tmp_path)
    old, new = s.new_recovery_code(), s.new_recovery_code()
    assert old != new and not s.check_recovery_code(old) and s.check_recovery_code(new)


def test_using_the_code_forces_a_new_password_and_is_single_use(tmp_path):
    s = store(tmp_path)
    s.set_password("correct horse")
    code = s.new_recovery_code()
    assert s.use_recovery_code("WRONG-WRONG-WRONG-WRONG-WRON", "new password 1") is False
    assert s.check_password("correct horse") and s.has_recovery_code()
    with pytest.raises(CredentialError):                            # a bad new password does not burn the code
        s.use_recovery_code(code, "short")
    assert s.check_recovery_code(code)
    assert s.use_recovery_code(code, "new password 1") is True
    assert s.check_password("new password 1") and not s.check_password("correct horse")
    assert not s.has_recovery_code()
    assert s.use_recovery_code(code, "new password 2") is False
    assert s.check_password("new password 1")


def test_unlock_requests_are_seen_once_by_a_running_loop(tmp_path):
    s = store(tmp_path)
    w = UnlockWatcher(s)
    assert not w.requested()
    s.request_unlock()
    assert w.requested() and not w.requested()
    s.request_unlock()
    s.request_unlock()
    assert w.requested() and not w.requested()


def test_an_old_request_does_not_unlock_a_loop_that_starts_later(tmp_path):
    s = store(tmp_path)
    s.request_unlock()
    assert not UnlockWatcher(s).requested()


def test_old_unlock_requests_are_trimmed(tmp_path):
    s = store(tmp_path)
    for _ in range(60):
        s.request_unlock()
    assert s.latest_unlock_id() == 60


def test_a_damaged_file_means_nothing_saved_and_never_raises(tmp_path):
    p = tmp_path / "credentials.db"
    p.write_bytes(b"this is not a database")
    s = CredentialStore(p)
    assert not s.has_password() and not s.has_recovery_code() and not s.check_password("x")
    assert s.latest_unlock_id() == 0 and not UnlockWatcher(s).requested()


def test_the_path_comes_from_the_environment_or_system_yaml(tmp_path):
    assert default_path(env={"HEYCOLE_CREDENTIALS_DB": str(tmp_path / "e.db")}) == tmp_path / "e.db"
    cfg = tmp_path / "system.yaml"
    cfg.write_text("security:\n  credentials_db: ./data/mine.db\n", encoding="utf-8")
    assert default_path(cfg, env={}).name == "mine.db"
    assert default_path(tmp_path / "missing.yaml", env={}).name == "credentials.db"
