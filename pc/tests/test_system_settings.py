import json
import sqlite3
import subprocess

import pytest

from app.system_settings import SPECS, SettingsError, SettingsStore, read_overrides
from app.system_settings.service import file_info, tts_view, wakeword_view
from app.tts import TTSConfigError, load_tts_config
from app.tts.voices import list_voices, parse_voice_names
from app.wakeword.config import WakeWordConfig


@pytest.fixture
def db(tmp_path):
    return tmp_path / "system.db"


@pytest.fixture
def yaml_path(tmp_path):
    p = tmp_path / "system.yaml"
    p.write_text("tts:\n  voice: zira\n  rate: 1\n  volume: 80\n  enabled: true\n", encoding="utf-8")
    return p


# ------------------------------------------------------------------ the store
def test_saves_and_reads_back(db):
    s = SettingsStore(db)
    try:
        assert s.get_all() == {}
        out = s.set_many({"tts.rate": 3, "tts.voice": "david", "tts.enabled": False})
        assert out == {"tts.rate": 3, "tts.voice": "david", "tts.enabled": False}
    finally:
        s.close()
    assert read_overrides(db) == {"tts.rate": 3, "tts.voice": "david", "tts.enabled": False}


def test_a_later_save_replaces_the_earlier_value(db):
    s = SettingsStore(db)
    try:
        s.set_many({"tts.rate": 3})
        assert s.set_many({"tts.rate": -2}) == {"tts.rate": -2}
    finally:
        s.close()


def test_none_removes_a_saved_value(db):
    s = SettingsStore(db)
    try:
        s.set_many({"tts.rate": 3, "tts.volume": 50})
        assert s.set_many({"tts.rate": None}) == {"tts.volume": 50}
    finally:
        s.close()


@pytest.mark.parametrize("bad", [
    {"tts.rate": 11}, {"tts.rate": -11}, {"tts.rate": 1.5}, {"tts.rate": "3"}, {"tts.rate": True},
    {"tts.volume": 101}, {"tts.volume": -1}, {"tts.volume": "50"},
    {"tts.enabled": 1}, {"tts.enabled": "yes"},
    {"tts.voice": 5}, {"tts.voice": "x" * 61},
    {"tts.voice": "a'; Remove-Item *"}, {"tts.voice": "a$b"}, {"tts.voice": "a`b"}, {"tts.voice": "a\nb"},
    {"tts.engine": "piper"}, {"nope": 1}, {},
])
def test_bad_values_and_names_are_refused(db, bad):
    s = SettingsStore(db)
    try:
        with pytest.raises(SettingsError):
            s.set_many(bad)
        assert s.get_all() == {}
    finally:
        s.close()


def test_real_windows_voice_names_are_allowed(db):
    s = SettingsStore(db)
    try:
        name = "Microsoft Zira Desktop - English (United States)"
        assert s.set_many({"tts.voice": name}) == {"tts.voice": name}
        assert s.set_many({"tts.voice": ""}) == {"tts.voice": ""}          # "" = the Windows default voice
        assert s.set_many({"tts.voice": "  david  "}) == {"tts.voice": "david"}
    finally:
        s.close()


def test_one_bad_value_saves_nothing_from_the_same_request(db):
    s = SettingsStore(db)
    try:
        s.set_many({"tts.volume": 40})
        with pytest.raises(SettingsError):
            s.set_many({"tts.rate": 2, "tts.volume": 500})
        assert s.get_all() == {"tts.volume": 40}
    finally:
        s.close()


def test_reset_removes_everything_and_counts(db):
    s = SettingsStore(db)
    try:
        s.set_many({"tts.rate": 2, "tts.volume": 40})
        assert s.reset() == 2
        assert s.reset() == 0
        assert s.get_all() == {}
    finally:
        s.close()


def test_reset_only_touches_the_settings_table(db):
    s = SettingsStore(db)
    try:
        s.set_many({"tts.rate": 2})
        s._db.execute("CREATE TABLE other(x)")
        s._db.execute("INSERT INTO other VALUES(1)")
        s._db.commit()
        s.reset()
        assert s._db.execute("SELECT COUNT(*) FROM other").fetchone()[0] == 1
    finally:
        s.close()


def test_every_spec_key_belongs_to_a_section_we_wire_up():
    assert set(SPECS) == {"tts.voice", "tts.rate", "tts.volume", "tts.enabled"}


# ------------------------------------------------------------------ reading never breaks the voice loop
def test_reading_a_missing_database_gives_nothing_and_creates_nothing(tmp_path):
    p = tmp_path / "sub" / "system.db"
    assert read_overrides(p) == {}
    assert not p.exists() and not p.parent.exists()


def test_reading_a_damaged_file_gives_nothing(db):
    db.write_bytes(b"this is not a database at all" * 20)
    assert read_overrides(db) == {}


def test_reading_a_database_without_the_table_gives_nothing(db):
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE unrelated(a)")
    c.commit()
    c.close()
    assert read_overrides(db) == {}


def test_hand_edited_bad_rows_are_skipped_not_trusted(db):
    s = SettingsStore(db)
    s.set_many({"tts.volume": 40})
    s._db.executemany("INSERT INTO settings VALUES(?,?,0)", [
        ("tts.rate", json.dumps(99)),            # out of range
        ("tts.voice", json.dumps("a'; evil")),   # not allowed
        ("tts.enabled", "not json"),             # not even json
        ("something.else", json.dumps(1)),       # unknown key
    ])
    s._db.commit()
    s.close()
    assert read_overrides(db) == {"tts.volume": 40}


# ------------------------------------------------------------------ the voice loop's settings
def test_dashboard_values_win_over_yaml(yaml_path, db):
    s = SettingsStore(db)
    s.set_many({"tts.rate": -3, "tts.voice": "david"})
    s.close()
    cfg = load_tts_config(yaml_path, overrides=read_overrides(db))
    assert (cfg.voice, cfg.rate, cfg.volume, cfg.enabled) == ("david", -3, 80, True)


def test_no_overrides_means_the_yaml_values(yaml_path):
    cfg = load_tts_config(yaml_path, overrides={})
    assert (cfg.voice, cfg.rate, cfg.volume) == ("zira", 1, 80)


def test_default_reads_system_db_from_the_environment(yaml_path, db, monkeypatch):
    s = SettingsStore(db)
    s.set_many({"tts.volume": 10})
    s.close()
    monkeypatch.setenv("HEYCOLE_SYSTEM_DB", str(db))
    assert load_tts_config(yaml_path).volume == 10


def test_unrelated_override_keys_are_ignored(yaml_path):
    cfg = load_tts_config(yaml_path, overrides={"wakeword.threshold": 0.9, "tts.bogus": 1})
    assert cfg.rate == 1


def test_an_out_of_range_override_still_fails_loudly(yaml_path):
    with pytest.raises(TTSConfigError):
        load_tts_config(yaml_path, overrides={"tts.rate": 50})


# ------------------------------------------------------------------ views for the dashboard
def test_tts_view_shows_effective_defaults_and_what_was_customised(yaml_path, db):
    s = SettingsStore(db)
    s.set_many({"tts.rate": 5})
    s.close()
    v = tts_view(yaml_path, db)
    assert v["values"] == {"voice": "zira", "rate": 5, "volume": 80, "enabled": True}
    assert v["defaults"]["rate"] == 1
    assert v["customised"] == ["rate"]


def test_tts_view_with_nothing_saved(yaml_path, db):
    v = tts_view(yaml_path, db)
    assert v["customised"] == [] and v["values"] == v["defaults"]


def test_wakeword_view_says_placeholder_when_no_custom_model(tmp_path):
    cfg = WakeWordConfig(model_path=str(tmp_path / "missing.onnx"), placeholder_model="hey_jarvis")
    v = wakeword_view(cfg)
    assert v["custom_model_present"] is False and v["using_placeholder"] is True
    assert v["placeholder_model"] == "hey_jarvis" and v["phrase"] == "hey cole"
    assert "path" not in json.dumps(v).lower()


def test_wakeword_view_with_a_custom_model(tmp_path):
    m = tmp_path / "hey_cole.onnx"
    m.write_bytes(b"x")
    v = wakeword_view(WakeWordConfig(model_path=str(m)))
    assert v["custom_model_present"] is True and v["using_placeholder"] is False
    assert v["placeholder_model"] == ""


def test_file_info_never_returns_the_path(tmp_path):
    f = tmp_path / "a.db"
    f.write_bytes(b"1234")
    assert file_info(f) == {"exists": True, "size_bytes": 4}
    assert file_info(tmp_path / "nope.db") == {"exists": False, "size_bytes": None}
    assert file_info(None) == {"exists": None, "size_bytes": None}


# ------------------------------------------------------------------ voice list
def test_voice_names_are_parsed_cleaned_and_deduplicated():
    text = "Microsoft David Desktop\r\n\r\n  Microsoft Zira Desktop \nMicrosoft David Desktop\n" + "x" * 200
    assert parse_voice_names(text) == ["Microsoft David Desktop", "Microsoft Zira Desktop"]


def test_voice_list_is_empty_off_windows():
    assert list_voices(run=lambda *a, **k: pytest.fail("must not run"), platform="linux") == []


def test_voice_list_on_windows_runs_powershell_once():
    calls = []

    def fake(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="Microsoft Zira Desktop\nMicrosoft David Desktop\n", stderr="")
    assert list_voices(run=fake, platform="win32") == ["Microsoft Zira Desktop", "Microsoft David Desktop"]
    assert len(calls) == 1 and calls[0][0] == "powershell"


@pytest.mark.parametrize("how", ["timeout", "missing", "failed"])
def test_voice_list_problems_give_an_empty_list(how):
    def fake(cmd, **kw):
        if how == "timeout":
            raise subprocess.TimeoutExpired(cmd, 1)
        if how == "missing":
            raise FileNotFoundError("powershell")
        return subprocess.CompletedProcess(cmd, 1, stdout="junk", stderr="boom")
    assert list_voices(run=fake, platform="win32") == []
