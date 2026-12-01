import pytest


@pytest.fixture(autouse=True)
def _private_commands_db(tmp_path, monkeypatch):
    """Tests never touch your real pc/data/commands.db."""
    monkeypatch.setenv("HEYCOLE_COMMANDS_DB", str(tmp_path / "commands_test.db"))
    monkeypatch.setenv("HEYCOLE_ACTIVITY_DB", str(tmp_path / "activity_test.db"))
    monkeypatch.setenv("HEYCOLE_SYSTEM_DB", str(tmp_path / "system_test.db"))      # 11F: dashboard-saved settings
    monkeypatch.setenv("HEYCOLE_CREDENTIALS_DB", str(tmp_path / "credentials_test.db"))   # Part 7: admin password + recovery code
