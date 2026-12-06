"""Security primitives: scrypt, Fernet, rate limiters, step-up auth, SSRF/URL/archive guards, redaction."""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import platform
import re
import secrets
import shutil
import stat
import tarfile
import tempfile
import threading
import time
import uuid
import zipfile
from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Header, HTTPException, UploadFile, status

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
    "alerts:read",
    "alerts:write",
]

RESERVED_SYSTEM_PORTS = {22, 8000, 8088, 11434, 5432, 6379}
PROTECTED_CONTAINERS = frozenset(
    {
        "coolify",
        "coolify-proxy",
        "coolify-db",
        "coolify-redis",
        "coolify-realtime",
        "mi9-dashboard",
        "postgres-main",
        "redis-cache",
    }
)

_SECRET_PATTERNS = [
    re.compile(r"mi9_tok_[A-Za-z0-9_-]{8,}"),
    re.compile(r"(?i)(authorization:\s*bearer\s+|bearer\s+)[A-Za-z0-9._-]{12,}"),
    re.compile(r"(?i)(password|secret|token|api_key|apikey|database_url)\s*[:=]\s*[^\s,;\"']{4,}"),
    re.compile(r"\b\d{7,12}:[A-Za-z0-9_-]{25,}\b"),
]


def redact_secrets(text: str, extra_secrets: list[str] | None = None) -> str:
    """Mask tokens, passwords, and configured platform secrets before logging/returning."""
    if not text:
        return text
    out = text
    cfg = get_settings()
    candidates = [
        cfg.secret_key,
        cfg.admin_password,
        cfg.agent_api_key,
        cfg.coolify_api_token,
        cfg.alert_telegram_bot_token,
    ]
    if extra_secrets:
        candidates.extend(extra_secrets)
    for secret in candidates:
        if secret and len(secret) >= 6 and not secret.startswith("change-this-") and secret != "changeme-mi9":
            out = out.replace(secret, "[REDACTED]")
    for pat in _SECRET_PATTERNS:
        out = pat.sub(lambda m: f"{m.group(1)}[REDACTED]" if m.lastindex else "[REDACTED]", out)
    return out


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
    except (InvalidToken, ValueError, TypeError) as exc:
        raise ValueError("Impossibile decifrare i segreti salvati (SECRET_KEY cambiata o dato corrotto)") from exc


def hash_agent_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_agent_token() -> tuple[str, str, str]:
    """Return (raw_token, token_hash, display_prefix)."""
    raw = f"mi9_tok_{secrets.token_urlsafe(28)}"
    return raw, hash_agent_token(raw), raw[:14]


class LoginRateLimiter:
    """Bounded in-memory sliding window rate limiter."""

    def __init__(self, max_failures: int = 10, window_seconds: int = 300, max_keys: int = 2048) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._lock = threading.Lock()
        self._failures: dict[str, deque[float]] = {}

    def _prune(self, dq: deque[float], now: float) -> None:
        cutoff = now - self.window_seconds
        while dq and dq[0] < cutoff:
            dq.popleft()

    def check(self, client_key: str) -> None:
        now = time.monotonic()
        with self._lock:
            dq = self._failures.get(client_key)
            if dq is None:
                return
            self._prune(dq, now)
            if not dq:
                self._failures.pop(client_key, None)
                return
            if len(dq) >= self.max_failures:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Troppi tentativi falliti. Riprova tra qualche minuto.",
                )

    def record_failure(self, client_key: str) -> None:
        now = time.monotonic()
        with self._lock:
            if client_key not in self._failures and len(self._failures) >= self.max_keys:
                # Evict oldest inserted key
                oldest_key = next(iter(self._failures))
                self._failures.pop(oldest_key, None)
            dq = self._failures.setdefault(client_key, deque())
            self._prune(dq, now)
            dq.append(now)

    def reset(self, client_key: str) -> None:
        with self._lock:
            self._failures.pop(client_key, None)


login_rate_limiter = LoginRateLimiter(max_failures=10, window_seconds=300)
agent_auth_rate_limiter = LoginRateLimiter(max_failures=25, window_seconds=300)
step_up_rate_limiter = LoginRateLimiter(max_failures=8, window_seconds=300)


class WebSocketTicketStore:
    """Bounded short-lived single-use tickets bound to (username, scope, client_ip, origin)."""

    def __init__(self, ttl_seconds: int = 30, max_tickets: int = 256) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_tickets = max_tickets
        self._lock = threading.Lock()
        self._tickets: dict[str, tuple[str, str, str, str, float]] = {}

    def _purge_expired_locked(self, now: float) -> None:
        expired = [k for k, (_, _, _, _, t) in self._tickets.items() if t < now]
        for k in expired:
            self._tickets.pop(k, None)

    def issue(self, username: str, scope: str = "terminal", client_ip: str = "", origin: str = "") -> str:
        ticket = secrets.token_urlsafe(24)
        now = time.monotonic()
        exp = now + self.ttl_seconds
        with self._lock:
            self._purge_expired_locked(now)
            while len(self._tickets) >= self.max_tickets:
                oldest = next(iter(self._tickets))
                self._tickets.pop(oldest, None)
            self._tickets[ticket] = (username, scope, client_ip, origin, exp)
        return ticket

    def consume(
        self, ticket: str, expected_scope: str = "", client_ip: str = "", origin: str = ""
    ) -> str | None:
        now = time.monotonic()
        with self._lock:
            self._purge_expired_locked(now)
            entry = self._tickets.pop(ticket, None)
        if not entry:
            return None
        username, scope, bound_ip, bound_origin, exp = entry
        if exp < now:
            return None
        if expected_scope and scope != expected_scope:
            return None
        if bound_ip and client_ip and bound_ip != client_ip:
            return None
        if bound_origin and origin and bound_origin != origin:
            return None
        return username


ws_ticket_store = WebSocketTicketStore()


def _step_up_signing_key(settings: Settings) -> bytes:
    return hashlib.sha256(f"mi9-step-up:{settings.secret_key}".encode("utf-8")).digest()


def sign_step_up_payload(payload: dict[str, Any], settings: Settings) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii")
    sig = hmac.new(_step_up_signing_key(settings), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def parse_step_up_token(token: str, settings: Settings) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    b64, sig = token.rsplit(".", 1)
    expected = hmac.new(_step_up_signing_key(settings), b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        raw = base64.urlsafe_b64decode(b64.encode("ascii"))
        parsed = json.loads(raw.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def validate_http_url(url: str, allow_empty: bool = True) -> str:
    clean = (url or "").strip()
    if not clean:
        if allow_empty:
            return ""
        raise ValueError("URL obbligatorio")
    parsed = urlparse(clean)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("URL non valido: sono consentiti solo schemi http:// o https://")
    return clean


def validate_health_url(health_url: str, allowed_ports: list[int] | None = None) -> str:
    clean = (health_url or "").strip()
    if not clean:
        return ""
    parsed = urlparse(clean)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("health_url deve usare http:// o https://")
    host = parsed.hostname.lower()
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)

    # Block cloud metadata and reserved platform ports
    try:
        ip_obj = ipaddress.ip_address(host)
        if ip_obj.is_link_local:
            raise ValueError("health_url non può puntare a indirizzi link-local/metadata")
        is_allowed_host = ip_obj.is_loopback or str(ip_obj).startswith("172.")
    except ValueError as exc:
        if "link-local" in str(exc):
            raise
        is_allowed_host = host in {"localhost", "host.docker.internal"} or host.startswith("mi9-")

    if not is_allowed_host:
        raise ValueError(f"health_url host non consentito per SSRF protection: {host}")
    if port in RESERVED_SYSTEM_PORTS:
        raise ValueError(f"health_url non può interrogare la porta di sistema {port}")
    if allowed_ports:
        clean_allowed = set()
        for p in allowed_ports:
            try:
                clean_allowed.add(int(str(p).split(":")[-1]))
            except ValueError:
                continue
        if clean_allowed and port not in clean_allowed:
            raise ValueError(f"health_url porta {port} non dichiarata tra le porte del progetto ({sorted(clean_allowed)})")
    return clean


async def stream_upload_to_tempfile(upload: UploadFile, max_bytes: int) -> Path:
    """Stream UploadFile to a temporary file enforcing max_bytes before exhausting RAM."""
    tmp = tempfile.NamedTemporaryFile(delete=False, prefix="mi9_up_")
    tmp_path = Path(tmp.name)
    total = 0
    try:
        while True:
            chunk = await upload.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"File troppo grande (limite {max_bytes // (1024 * 1024)} MB)",
                )
            tmp.write(chunk)
        tmp.flush()
    except Exception:
        tmp.close()
        tmp_path.unlink(missing_ok=True)
        raise
    tmp.close()
    return tmp_path


def safe_extract_archive(
    archive_path: Path,
    filename: str,
    dest: Path,
    max_files: int = 2500,
    max_total_bytes: int = 200 * 1024 * 1024,
    required_prefix: str = "",
) -> None:
    """Safely extract tar/tar.gz/tgz/zip guarding against zip-slip, symlinks, specials, and bombs."""
    dest_root = dest.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    lower = filename.lower()
    total_bytes = 0
    file_count = 0

    if lower.endswith(".zip"):
        with zipfile.ZipFile(archive_path) as zf:
            infos = zf.infolist()
            if len(infos) > max_files:
                raise ValueError(f"Archivio contiene troppi elementi (>{max_files})")
            for info in infos:
                mode = (info.external_attr >> 16) & 0o170000
                if stat.S_ISLNK(mode):
                    raise PermissionError(f"Symlink non consentito nell'archivio: {info.filename}")
                rel_name = info.filename.replace("\\", "/").lstrip("/")
                if not rel_name or rel_name.startswith("/") or ".." in Path(rel_name).parts:
                    raise PermissionError(f"Percorso non valido nell'archivio: {info.filename}")
                if required_prefix and not (rel_name == required_prefix.rstrip("/") or rel_name.startswith(required_prefix)):
                    raise PermissionError(f"Elemento fuori prefisso atteso ({required_prefix}): {info.filename}")
                target = (dest_root / rel_name).resolve()
                if not target.is_relative_to(dest_root):
                    raise PermissionError(f"Zip-slip bloccato nell'archivio: {info.filename}")
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                file_count += 1
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(target, "wb") as out:
                    while True:
                        buf = src.read(65536)
                        if not buf:
                            break
                        total_bytes += len(buf)
                        if total_bytes > max_total_bytes:
                            raise ValueError("Archivio supera la dimensione massima decompressa consentita")
                        out.write(buf)
        return

    if lower.endswith((".tar.gz", ".tgz", ".tar")):
        with tarfile.open(archive_path, mode="r:*") as tf:
            members = tf.getmembers()
            if len(members) > max_files:
                raise ValueError(f"Archivio contiene troppi elementi (>{max_files})")
            for m in members:
                if m.issym() or m.islnk() or not (m.isfile() or m.isdir()):
                    raise PermissionError(f"Elemento non consentito nell'archivio (symlink/link/device): {m.name}")
                rel_name = m.name.replace("\\", "/")
                if rel_name.startswith("/") or ".." in Path(rel_name).parts:
                    raise PermissionError(f"Zip-slip bloccato nell'archivio: {m.name}")
                if required_prefix and not (rel_name == required_prefix.rstrip("/") or rel_name.startswith(required_prefix)):
                    raise PermissionError(f"Elemento fuori prefisso atteso ({required_prefix}): {m.name}")
                target = (dest_root / rel_name).resolve()
                if not target.is_relative_to(dest_root):
                    raise PermissionError(f"Zip-slip bloccato nell'archivio: {m.name}")
                if m.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                file_count += 1
                target.parent.mkdir(parents=True, exist_ok=True)
                extracted = tf.extractfile(m)
                if extracted is None:
                    continue
                with extracted, open(target, "wb") as out:
                    while True:
                        buf = extracted.read(65536)
                        if not buf:
                            break
                        total_bytes += len(buf)
                        if total_bytes > max_total_bytes:
                            raise ValueError("Archivio supera la dimensione massima decompressa consentita")
                        out.write(buf)
                if os.name == "posix" and (m.mode & 0o111):
                    os.chmod(target, 0o755)
        return

    raise ValueError("Formato archivio supportato: .tar.gz, .tgz, .tar oppure .zip")


def require_destructive_confirm(
    x_mi9_confirm: str | None = Header(default=None, alias="X-MI9-Confirm"),
) -> None:
    """Deprecated header guard retained only to block callers missing step-up auth."""
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Conferma step-up server-side richiesta via POST /api/auth/step-up.",
    )
