"""Settings service (Part 11F): the settings the dashboard may change, stored in system.db.

    from app.system_settings import SettingsStore, read_overrides

    SettingsStore().set_many({"tts.rate": 2})       # the dashboard writes
    read_overrides()                                # the voice loop reads: {"tts.rate": 2}

system.db belongs to this service alone (plan Sections 4 and 10): commands, the voice profile, the wake word,
memory and credentials are never stored here and never touched from here.
"""
from .store import SPECS, SettingsError, SettingsStore, default_db_path, read_overrides

__all__ = ["SPECS", "SettingsError", "SettingsStore", "default_db_path", "read_overrides"]
