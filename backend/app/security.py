"""Security primitives: scrypt hashing, Fernet encryption, rate limiter, tokens, audit log."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Header, HTTPException, status

from app.config import Settings, get_settings

ALL_AGENT_SCOPES = [
    "server:read",
    "projects:read",
    "projects:deploy",
    "projects:rollback",
    "env:write",
    "docker:read",
    "docker:control",
    "coolify:read",
    "coolify:deploy",
    "files:read",
    "files:write",
    "logs:read",
]


def hash_password(password: str) -> str:
    """Create a salted scrypt password hash string."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32
    )
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, settings: Settings) -> bool:
    """Verify against ADMIN_PASSWORD_HASH (scrypt) if set, otherwise ADMIN_PASSWORD."""
    stored_hash = settings.admin_password_hash.strip()
    if stored_hash:
        parts = stored_hash.split("$")
        if len(parts) == 3 and parts[0] == "scrypt":
            try:
                salt = bytes.fromhex(parts[1])
                expected = bytes.fromhex(parts[2])
                derived = hashlib.scrypt(
                    password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=len(expected)
                )
                return hmac.compare_digest(derived, expected)
            except ValueError:
                return False
        return False
    return hmac.compare_digest(password, settings.admin_password)


def _fernet_instance(settings: Settings | None = None) -> Fernet:
    cfg = settings or get_settings()
    key_bytes = hashlib.sha256(f"mi9-fernet:{cfg.secret_key}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(key_bytes))


def encrypt_secret_dict(data: dict[str, Any], settings: Settings | None = None) -> str:
    if not data:
        return ""
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    return _fernet_instance(settings).encrypt(raw).decode("ascii")


def decrypt_secret_dict(token: str, settings: Settings | None = None) -> dict[str, Any]:
    if not token:
        return {}
    try:
        raw = _fernet_instance(settings).decrypt(token.encode("ascii"))
        parsed = json.loads(raw.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else {}
    except (InvalidToken, ValueError, TypeError):
        return {}


def hash_agent_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_agent_token() -> tuple[str, str, str]:
    """Return (raw_token, token_hash, display_prefix)."""
    raw = f"mi9_tok_{secrets.token_urlsafe(28)}"
    return raw, hash_agent_token(raw), raw[:14]


class LoginRateLimiter:
    """In-memory sliding window rate limiter for login brute-force protection."""

    def __init__(self, max_failures: int = 10, window_seconds: int = 300) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, dq: deque[float], now: float) -> None:
        cutoff = now - self.window_seconds
        while dq and dq[0] < cutoff:
            dq.popleft()

    def check(self, client_ip: str) -> None:
        now = time.monotonic()
        with self._lock:
            dq = self._failures[client_ip]
            self._prune(dq, now)
            if len(dq) >= self.max_failures:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Troppi tentativi falliti. Riprova tra qualche minuto.",
                )

    def record_failure(self, client_ip: str) -> None:
        now = time.monotonic()
        with self._lock:
            dq = self._failures[client_ip]
            self._prune(dq, now)
            dq.append(now)

    def reset(self, client_ip: str) -> None:
        with self._lock:
            self._failures.pop(client_ip, None)


login_rate_limiter = LoginRateLimiter()


class WebSocketTicketStore:
    """Short-lived single-use tickets for WebSocket handshake without JWT in query."""

    def __init__(self, ttl_seconds: int = 30) -> None:
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._tickets: dict[str, tuple[str, float]] = {}

    def issue(self, username: str) -> str:
        ticket = secrets.token_urlsafe(24)
        exp = time.monotonic() + self.ttl_seconds
        with self._lock:
            now = time.monotonic()
            expired = [k for k, (_, t) in self._tickets.items() if t < now]
            for k in expired:
                self._tickets.pop(k, None)
            self._tickets[ticket] = (username, exp)
        return ticket

    def consume(self, ticket: str) -> str | None:
        now = time.monotonic()
        with self._lock:
            entry = self._tickets.pop(ticket, None)
        if not entry:
            return None
        username, exp = entry
        return username if exp >= now else None


ws_ticket_store = WebSocketTicketStore()


def require_destructive_confirm(
    x_mi9_confirm: str | None = Header(default=None, alias="X-MI9-Confirm"),
) -> None:
    """Guard destructive operations with explicit confirmation header."""
    if not x_mi9_confirm or x_mi9_confirm.lower() not in {"true", "1", "yes"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Operazione distruttiva: conferma richiesta (header X-MI9-Confirm: true).",
        )
