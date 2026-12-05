"""Jailed server file manager confined to ALLOWED_FILE_ROOTS."""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import get_settings

MAX_EDIT_BYTES = 2 * 1024 * 1024  # 2 MB


def list_roots() -> list[dict[str, str]]:
    roots = get_settings().resolved_file_roots
    return [{"id": str(i), "name": r.name or str(r), "path": str(r)} for i, r in enumerate(roots)]


def resolve_jailed_path(raw_path: str | None) -> Path:
    """Resolve user path and strictly enforce confinement within ALLOWED_FILE_ROOTS."""
    roots = get_settings().resolved_file_roots
    if not roots:
        raise PermissionError("Nessuna root autorizzata per il File Manager")

    if not raw_path or not raw_path.strip():
        target = roots[0]
    else:
        candidate = Path(raw_path)
        target = candidate if candidate.is_absolute() else (roots[0] / candidate)

    # Resolve parent/target safely to defeat '..' and symlink escapes
    resolved = target.resolve()
    if not any(resolved == root or resolved.is_relative_to(root) for root in roots):
        raise PermissionError(f"Accesso negato fuori dalle directory consentite: {raw_path}")
    return resolved


def list_directory(raw_path: str | None) -> dict[str, Any]:
    target = resolve_jailed_path(raw_path)
    target.mkdir(parents=True, exist_ok=True)
    if not target.is_dir():
        raise NotADirectoryError("Il percorso indicato non è una cartella")

    entries = []
    for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        try:
            st = item.stat()
            entries.append(
                {
                    "name": item.name,
                    "path": str(item.resolve()),
                    "is_dir": item.is_dir(),
                    "size_bytes": 0 if item.is_dir() else st.st_size,
                    "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(timespec="seconds"),
                }
            )
        except OSError:
            continue
    return {"path": str(target), "parent": str(target.parent), "entries": entries}


def read_file_content(raw_path: str) -> dict[str, Any]:
    target = resolve_jailed_path(raw_path)
    if not target.is_file():
        raise FileNotFoundError(f"File non trovato: {raw_path}")
    size = target.stat().st_size
    if size > MAX_EDIT_BYTES:
        raise ValueError("File troppo grande per modifica inline (limite 2 MB)")
    content = target.read_text(encoding="utf-8", errors="replace")
    return {"path": str(target), "name": target.name, "size_bytes": size, "content": content}


def write_file_content(raw_path: str, content: str) -> dict[str, Any]:
    target = resolve_jailed_path(raw_path)
    if len(content.encode("utf-8")) > MAX_EDIT_BYTES:
        raise ValueError("Contenuto superiore al limite di 2 MB")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(target)
    return {"path": str(target), "size_bytes": target.stat().st_size, "saved": True}


def save_uploaded_file(directory: str, filename: str, data: bytes) -> dict[str, Any]:
    safe_name = Path(filename).name
    if not safe_name or safe_name in {".", ".."}:
        raise ValueError("Nome file non valido")
    dest_dir = resolve_jailed_path(directory)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = resolve_jailed_path(str(dest_dir / safe_name))
    dest.write_bytes(data)
    return {"path": str(dest), "name": safe_name, "size_bytes": len(data)}


def create_directory(raw_path: str) -> dict[str, Any]:
    target = resolve_jailed_path(raw_path)
    target.mkdir(parents=True, exist_ok=True)
    return {"path": str(target), "created": True}


def delete_path(raw_path: str) -> dict[str, Any]:
    roots = get_settings().resolved_file_roots
    target = resolve_jailed_path(raw_path)
    if any(target == root for root in roots):
        raise PermissionError("Impossibile eliminare una directory root")
    if not target.exists():
        raise FileNotFoundError(f"Percorso non trovato: {raw_path}")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    return {"path": str(target), "deleted": True}
