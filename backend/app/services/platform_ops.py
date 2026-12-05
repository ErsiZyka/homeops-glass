"""Platform snapshot, restore, and version info operations."""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
from pathlib import Path
from typing import Any

from app.config import PROJECT_ROOT, get_settings
from app.db import db, utc_now_iso


def _snapshots_dir() -> Path:
    d = get_settings().resolved_data_dir / "backups" / "platform"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_platform_info() -> dict[str, Any]:
    git_commit = "unknown"
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            git_commit = proc.stdout.strip()
    except Exception:
        pass

    db_size_kb = round(db.db_path.stat().st_size / 1024.0, 1) if db.db_path.exists() else 0.0
    snaps = list_snapshots()
    return {
        "version": "2.0.0",
        "git_commit": git_commit,
        "db_path": str(db.db_path),
        "db_size_kb": db_size_kb,
        "snapshots_count": len(snaps),
        "snapshots": snaps,
    }


def list_snapshots() -> list[dict[str, Any]]:
    sdir = _snapshots_dir()
    items = []
    for f in sorted(sdir.glob("mi9_platform_*.db"), reverse=True):
        st = f.stat()
        items.append(
            {
                "name": f.name,
                "size_kb": round(st.st_size / 1024.0, 1),
                "created_at": utc_now_iso(),
            }
        )
    return items[:20]


def create_snapshot() -> dict[str, Any]:
    stamp = utc_now_iso().replace(":", "-")
    dest = _snapshots_dir() / f"mi9_platform_{stamp}.db"
    with db.connect() as src:
        dst = sqlite3.connect(str(dest))
        src.backup(dst)
        dst.close()
    return {
        "ok": True,
        "name": dest.name,
        "path": str(dest),
        "size_kb": round(dest.stat().st_size / 1024.0, 1),
    }


def restore_snapshot(name: str) -> dict[str, Any]:
    sdir = _snapshots_dir().resolve()
    target = (sdir / Path(name).name).resolve()
    if not target.is_relative_to(sdir) or not target.is_file():
        raise FileNotFoundError(f"Snapshot non trovato: {name}")

    safety = sdir / f"pre_restore_{utc_now_iso().replace(':', '-')}.db"
    shutil.copy2(db.db_path, safety)
    src = sqlite3.connect(str(target))
    with db.connect() as dst:
        src.backup(dst)
    src.close()
    return {"ok": True, "restored": target.name, "safety_copy": safety.name}
