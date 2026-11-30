"""Dashboard login + tokens (Part 11B). Standard library only, no network.

- Passwords are checked against a scrypt hash, compared in constant time.
- A token is `payload.signature` (HMAC-SHA256). It carries only a subject and an expiry; it cannot be
  edited without the secret, and it stops working when it expires.
- LoginLimiter blocks repeated wrong passwords from one address.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict, deque
from typing import Callable, Deque, Dict, Optional

MIN_PASSWORD = 8
_N, _R, _P = 2 ** 14, 8, 1


class AuthError(Exception):
    pass


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def hash_password(password: str, salt: Optional[bytes] = None) -> str:
    if len(password) < MIN_PASSWORD:
        raise AuthError(f"password must be at least {MIN_PASSWORD} characters")
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(dk)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, dk = stored.split("$")
        if scheme != "scrypt":
            return False
        calc = hashlib.scrypt(password.encode("utf-8"), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(calc, _unb64(dk))
    except Exception:
        return False


class TokenSigner:
    def __init__(self, secret: bytes, ttl_s: int = 12 * 3600, clock: Callable[[], float] = time.time):
        if len(secret) < 16:
            raise AuthError("token secret is too short")
        self._secret, self.ttl_s, self._clock = secret, int(ttl_s), clock

    def _sig(self, body: str) -> str:
        return _b64(hmac.new(self._secret, body.encode("ascii"), hashlib.sha256).digest())

    def issue(self, subject: str = "owner") -> str:
        body = _b64(json.dumps({"sub": subject, "exp": int(self._clock()) + self.ttl_s}, separators=(",", ":")).encode())
        return f"{body}.{self._sig(body)}"

    def verify(self, token: str) -> Dict[str, object]:
        try:
            body, sig = token.split(".")
            if not hmac.compare_digest(sig, self._sig(body)):
                raise AuthError("bad token")
            payload = json.loads(_unb64(body))
        except AuthError:
            raise
        except Exception:
            raise AuthError("bad token")
        if not isinstance(payload, dict) or payload.get("exp", 0) < self._clock():
            raise AuthError("token expired")
        return payload


class LoginLimiter:
    """Allow `max_failures` wrong passwords per `window_s` per key (for example an IP address)."""

    def __init__(self, max_failures: int = 5, window_s: float = 60.0, clock: Callable[[], float] = time.monotonic):
        self.max_failures, self.window_s, self._clock = max_failures, window_s, clock
        self._fails: Dict[str, Deque[float]] = defaultdict(deque)

    def _trim(self, key: str) -> Deque[float]:
        q, now = self._fails[key], self._clock()
        while q and now - q[0] > self.window_s:
            q.popleft()
        return q

    def blocked(self, key: str) -> bool:
        return len(self._trim(key)) >= self.max_failures

    def record_failure(self, key: str) -> None:
        self._trim(key).append(self._clock())

    def reset(self, key: str) -> None:
        self._fails.pop(key, None)
