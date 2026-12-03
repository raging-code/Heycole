"""Admin password and recovery code from the command line (Part 7). Works without the dashboard running.

    python -m app.credentials status           what is saved (never the secrets themselves)
    python -m app.credentials set-password     set or change the admin password (asks for the current one if saved)
    python -m app.credentials recovery-code    make a new recovery code (asks for the password); shown once
    python -m app.credentials recover          use the recovery code: set a new password (the code is then used up)
    python -m app.credentials unlock           unlock Cole's voice loop after too many failed voice checks (asks for the password)
"""
from __future__ import annotations

import getpass
import sys
import time

from .lock import LockState
from .store import CredentialError, CredentialStore


def _when(ts) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else "never"


def _ask(prompt: str) -> str:
    return getpass.getpass(prompt)


def _new_password() -> str:
    first = _ask("New password: ")
    if first != _ask("New password again: "):
        raise CredentialError("the two passwords are not the same")
    return first


def _need_password(store: CredentialStore) -> bool:
    if not store.has_password():
        print("No admin password is saved yet. Set one first:  python -m app.credentials set-password")
        return False
    if not store.check_password(_ask("Admin password: ")):
        print("That password is wrong.")
        return False
    return True


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    what = args[0] if args else "status"
    store = CredentialStore()
    try:
        if what == "status":
            print(f"Admin password : {'saved ' + _when(store.password_updated_at()) if store.has_password() else 'not saved (the dashboard uses its start-up password)'}")
            print(f"Recovery code  : {'saved ' + _when(store.recovery_code_created_at()) if store.has_recovery_code() else 'none (make one: recovery-code)'}")
            return 0
        if what == "set-password":
            if store.has_password() and not _need_password(store):
                return 1
            store.set_password(_new_password())
            print("Saved. The dashboard now uses this password.")
            return 0
        if what == "recovery-code":
            if not _need_password(store):
                return 1
            code = store.new_recovery_code()
            print("\nYour recovery code (shown once, write it down and keep it somewhere safe):\n")
            print(f"    {code}\n")
            print("It works once. Any older code no longer works.")
            return 0
        if what == "recover":
            if not store.has_recovery_code():
                print("There is no recovery code saved.")
                return 1
            code = _ask("Recovery code: ")
            if not store.check_recovery_code(code):
                print("That recovery code is wrong.")
                return 1
            store.use_recovery_code(code, _new_password())
            store.request_unlock()
            LockState.beside(store.path).set(False)
            print("Done. The password is changed and the code is used up. Make a new one:  python -m app.credentials recovery-code")
            return 0
        if what == "unlock":
            if not _need_password(store):
                return 1
            store.request_unlock()
            LockState.beside(store.path).set(False)
            print("Asked Cole's voice loop to unlock. If it is running it unlocks within a second or two.")
            return 0
    except CredentialError as exc:
        print(f"Not saved: {exc}.")
        return 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
