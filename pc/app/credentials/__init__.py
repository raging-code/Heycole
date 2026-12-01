"""
Admin password + offline recovery code (Part 7)

    from app.credentials import CredentialStore
    store = CredentialStore()
    store.set_password("a long password")
    code = store.new_recovery_code()            # shown once, only its hash is kept
    store.use_recovery_code(code, "new password")   # single use, forces a new password

Command line:  python -m app.credentials status | set-password | recovery-code | recover | unlock
See docs/PART7.md.
"""
from .store import (CODE_LENGTH, MAX_PASSWORD, MIN_PASSWORD, CredentialError, CredentialStore, UnlockWatcher,
                    check_new_password, normalize_code)

__all__ = ["CODE_LENGTH", "MAX_PASSWORD", "MIN_PASSWORD", "CredentialError", "CredentialStore", "UnlockWatcher",
           "check_new_password", "normalize_code"]
