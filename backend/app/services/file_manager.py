"""Jailed server file manager confined to ALLOWED_FILE_ROOTS with agent secret isolation."""

from __future__ import annotations

import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import PROJECT_ROOT, get_settings

MAX_EDIT_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB

_SENSITIVE_NAMES = {".env", ".env.enc", "mi9_ed25519", "mi9_ed25519.pub", "id_rsa", "id_ed25519", "known_hosts"}
_SENSITIVE_SUFFIXES = (".pem", ".key", ".p12", ".pfx")


def _roots_for_caller(is_agent: bool = False) -> list[Path]:
    cfg = get_settings()
    if cfg.allowed_file_roots.strip():
        return cfg.resolved_file_roots
    return cfg.resolved_agent_file_roots if is_agent else cfg.resolved_file_roots


def _is_sensitive_filename(name: str) -> bool:
    low = name.lower()
    if low in _SENSITIVE_NAMES or low.startswith(".env."):
        return True
    return any(low.endswith(sfx) for sfx in _SENSITIVE_SUFFIXES)


def list_roots(is_agent: bool = False) -> list[dict[str, str]]:
    roots = _roots_for_caller(is_agent=is_agent)
    return [{"id": str(i), "name": r.name or str(r), "path": str(r)} for i, r in enumerate(roots)]


def resolve_jailed_path(raw_path: str | None, is_agent: bool = False, check_sensitive: bool = False) -> Path:
    """Resolve user path and strictly enforce confinement within authorized roots."""
    roots = _roots_for_caller(is_agent=is_agent)
    if not roots:
        raise PermissionError("Nessuna root autorizzata per il File Manager")

    if not raw_path or not raw_path.strip():
        target = roots[0]
    else:
        candidate = Path(raw_path)
        target = candidate if candidate.is_absolute() else (roots[0] / candidate)

    resolved = target.resolve()
    if not any(resolved == root or resolved.is_relative_to(root) for root in roots):
        raise PermissionError(f"Accesso negato fuori dalle directory consentite: {raw_path}")
    if (is_agent or check_sensitive) and is_agent and _is_sensitive_filename(resolved.name):
        raise PermissionError("Accesso ai file di configurazione/chiavi riservato all'amministratore")
    return resolved


def list_directory(raw_path: str | None, is_agent: bool = False) -> dict[str, Any]:
    roots = _roots_for_caller(is_agent=is_agent)
    target = resolve_jailed_path(raw_path, is_agent=is_agent)
    target.mkdir(parents=True, exist_ok=True)
    if not target.is_dir():
        raise NotADirectoryError("Il percorso indicato non è una cartella")

    entries = []
    for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        try:
            st = item.lstat()
            resolved = item.resolve()
            if not any(resolved == root or resolved.is_relative_to(root) for root in roots):
                continue
            if is_agent and _is_sensitive_filename(item.name):
                continue
            is_dir = item.is_dir() and not item.is_symlink()
            entries.append(
                {
                    "name": item.name,
                    "path": str(resolved),
                    "is_dir": is_dir,
                    "size_bytes": 0 if is_dir else st.st_size,
                    "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(timespec="seconds"),
                }
            )
        except OSError:
            continue
    return {"path": str(target), "parent": str(target.parent), "entries": entries}


def read_file_content(raw_path: str, is_agent: bool = False) -> dict[str, Any]:
    target = resolve_jailed_path(raw_path, is_agent=is_agent)
    if not target.is_file():
        raise FileNotFoundError(f"File non trovato: {raw_path}")
    size = target.stat().st_size
    if size > MAX_EDIT_BYTES:
        raise ValueError("File troppo grande per modifica inline (limite 2 MB)")
    content = target.read_text(encoding="utf-8", errors="replace")
    return {"path": str(target), "name": target.name, "size_bytes": size, "content": content}


def write_file_content(raw_path: str, content: str, is_agent: bool = False) -> dict[str, Any]:
    target = resolve_jailed_path(raw_path, is_agent=is_agent)
    encoded = content.encode("utf-8")
    if len(encoded) > MAX_EDIT_BYTES:
        raise ValueError("Contenuto superiore al limite di 2 MB")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="wb", dir=target.parent, prefix=".mi9_tmp_", delete=False
    ) as tf:
        tmp_path = Path(tf.name)
        tf.write(encoded)
    tmp_path.replace(target)
    return {"path": str(target), "size_bytes": target.stat().st_size, "saved": True}


def save_uploaded_file_from_path(
    directory: str, filename: str, src_path: Path, is_agent: bool = False
) -> dict[str, Any]:
    safe_name = Path(filename).name
    if not safe_name or safe_name in {".", ".."}:
        raise ValueError("Nome file non valido")
    if is_agent and _is_sensitive_filename(safe_name):
        raise PermissionError("Caricamento di file segreti non consentito agli agenti")
    dest_dir = resolve_jailed_path(directory, is_agent=is_agent)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = resolve_jailed_path(str(dest_dir / safe_name), is_agent=is_agent)
    shutil.move(str(src_path), str(dest))
    return {"path": str(dest), "name": safe_name, "size_bytes": dest.stat().st_size}


def save_uploaded_file(directory: str, filename: str, data: bytes, is_agent: bool = False) -> dict[str, Any]:
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError(f"File supera limite upload ({MAX_UPLOAD_BYTES // (1024 * 1024)} MB)")
    safe_name = Path(filename).name
    if not safe_name or safe_name in {".", ".."}:
        raise ValueError("Nome file non valido")
    if is_agent and _is_sensitive_filename(safe_name):
        raise PermissionError("Caricamento di file segreti non consentito agli agenti")
    dest_dir = resolve_jailed_path(directory, is_agent=is_agent)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = resolve_jailed_path(str(dest_dir / safe_name), is_agent=is_agent)
    with tempfile.NamedTemporaryFile(
        mode="wb", dir=dest.parent, prefix=".mi9_up_", delete=False
    ) as tf:
        tmp_path = Path(tf.name)
        tf.write(data)
    tmp_path.replace(dest)
    return {"path": str(dest), "name": safe_name, "size_bytes": len(data)}


def create_directory(raw_path: str, is_agent: bool = False) -> dict[str, Any]:
    target = resolve_jailed_path(raw_path, is_agent=is_agent)
    target.mkdir(parents=True, exist_ok=True)
    return {"path": str(target), "created": True}


def delete_path(raw_path: str, is_agent: bool = False) -> dict[str, Any]:
    roots = _roots_for_caller(is_agent=is_agent)
    candidate = Path(raw_path)
    raw_target = candidate if candidate.is_absolute() else (roots[0] / candidate)
    if raw_target.is_symlink():
        # Verify parent is jailed and unlink symlink without touching target
        parent_resolved = raw_target.parent.resolve()
        if not any(parent_resolved == root or parent_resolved.is_relative_to(root) for root in roots):
            raise PermissionError("Accesso negato fuori dalle directory consentite")
        raw_target.unlink()
        return {"path": str(raw_target), "deleted": True}

    target = resolve_jailed_path(raw_path, is_agent=is_agent)
    if any(target == root for root in roots):
        raise PermissionError("Impossibile eliminare una directory root")
    if not target.exists():
        raise FileNotFoundError(f"Percorso non trovato: {raw_path}")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    return {"path": str(target), "deleted": True}
