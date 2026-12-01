"""Password hashing for credentials.db (Part 7). Standard library only (scrypt), no extra install.

Format:  scrypt$N$r$p$salt$hash   (the same format the dashboard login already uses, so either side can check it).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from typing import Optional

_N, _R, _P = 2 ** 14, 8, 1


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def hash_secret(secret: str, salt: Optional[bytes] = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.scrypt(secret.encode("utf-8"), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(dk)}"


def check_secret(secret: str, stored: str) -> bool:
    """True only for the right secret. A damaged or foreign hash is simply False, never an error."""
    try:
        scheme, n, r, p, salt, dk = stored.split("$")
        if scheme != "scrypt":
            return False
        calc = hashlib.scrypt(secret.encode("utf-8"), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(calc, _unb64(dk))
    except Exception:
        return False
