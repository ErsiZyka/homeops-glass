"""SQLite-backed compatibility store facade for existing services."""

from __future__ import annotations

import json
from typing import Any

from app.db import db, utc_now_iso


def _row_to_project(r: Any) -> dict[str, Any]:
    return {
        "id": r["id"],
        "name": r["name"],
        "slug": r["slug"],
        "type": r["type"],
        "runtime": r["runtime"],
        "path": r["path"],
        "url": r["url"],
        "coolify_uuid": r["coolify_uuid"],
        "docker_container": r["docker_container"],
        "status": r["status"],
        "deployed_by": r["deployed_by"],
        "version": r["version"],
        "previous_version": r["previous_version"],
        "release_history": json.loads(r["release_history_json"] or "[]"),
        "ports": json.loads(r["ports_json"] or "[]"),
        "health_url": r["health_url"],
        "resource_limits": json.loads(r["resource_limits_json"] or "{}"),
        "last_health_at": r["last_health_at"],
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
        "description": r["description"],
    }


def _row_to_workload(r: Any) -> dict[str, Any]:
    return {
        "id": r["id"],
        "name": r["name"],
        "category": r["category"],
        "runtime": r["runtime"],
        "target": r["target"],
        "schedule": r["schedule"],
        "schedule_cron": r["schedule_cron"],
        "description": r["description"],
        "status": r["status"],
        "last_run": r["last_run"],
        "auto_restart": bool(r["auto_restart"]),
        "pid": r["pid"],
        "last_exit_code": r["last_exit_code"],
        "resource_limits": json.loads(r["resource_limits_json"] or "{}"),
        "logs": json.loads(r["logs_json"] or "[]"),
    }


class SQLiteStoreFacade:
    """Provides clean domain queries and telemetry history backed by SQLite."""

    def push_telemetry(self, point: dict[str, Any]) -> None:
        db.push_telemetry(point)

    def get_telemetry_history(self, limit: int = 60) -> list[dict[str, Any]]:
        return db.get_telemetry_history(limit=limit)

    def list_projects(self) -> list[dict[str, Any]]:
        with db.connect() as conn:
            rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
        return [_row_to_project(r) for r in rows]

    def get_project_by_slug(self, slug: str) -> dict[str, Any] | None:
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE slug = ?", (slug,)).fetchone()
        return _row_to_project(row) if row else None

    def list_workloads(self) -> list[dict[str, Any]]:
        with db.connect() as conn:
            rows = conn.execute("SELECT * FROM workloads ORDER BY name").fetchall()
        return [_row_to_workload(r) for r in rows]

    def list_checklist(self) -> list[dict[str, Any]]:
        with db.connect() as conn:
            rows = conn.execute("SELECT * FROM hardware_checklist").fetchall()
        return [
            {
                "id": r["id"],
                "label": r["label"],
                "expected": r["expected"],
                "verified": bool(r["verified"]),
                "notes": r["notes"],
            }
            for r in rows
        ]

    def update_checklist(self, item_id: str, verified: bool, notes: str) -> dict[str, Any] | None:
        with db.connect() as conn:
            cur = conn.execute(
                "UPDATE hardware_checklist SET verified = ?, notes = ? WHERE id = ?",
                (1 if verified else 0, notes.strip(), item_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM hardware_checklist WHERE id = ?", (item_id,)).fetchone()
        return {
            "id": row["id"],
            "label": row["label"],
            "expected": row["expected"],
            "verified": bool(row["verified"]),
            "notes": row["notes"],
        }

    def list_quick_links(self) -> list[dict[str, Any]]:
        with db.connect() as conn:
            rows = conn.execute("SELECT * FROM quick_links ORDER BY name").fetchall()
        return [dict(r) for r in rows]

    def add_quick_link(self, link: dict[str, Any]) -> dict[str, Any]:
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO quick_links (id, name, url, category, description) VALUES (?, ?, ?, ?, ?)",
                (link["id"], link["name"], link["url"], link["category"], link.get("description", "")),
            )
        return link

    def delete_quick_link(self, link_id: str) -> bool:
        with db.connect() as conn:
            cur = conn.execute("DELETE FROM quick_links WHERE id = ?", (link_id,))
            return cur.rowcount > 0

    def list_backups(self) -> list[dict[str, Any]]:
        with db.connect() as conn:
            rows = conn.execute("SELECT * FROM backups ORDER BY name").fetchall()
            out = []
            for r in rows:
                runs = conn.execute(
                    "SELECT timestamp, status, size_mb, duration_s, artifact_path, message FROM backup_runs WHERE backup_id = ? ORDER BY id DESC LIMIT 10",
                    (r["id"],),
                ).fetchall()
                item = dict(r)
                item["history"] = [dict(run) for run in runs]
                out.append(item)
        return out


store = SQLiteStoreFacade()
