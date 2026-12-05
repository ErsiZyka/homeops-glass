"""System & workload alerting engine with SQLite persistence and optional Telegram push."""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from app.config import get_settings
from app.db import db, utc_now_iso
from app.services import docker_service
from app.services.system_monitor import get_system_snapshot, is_demo_mode
from app.store import store


def list_alerts(include_ack: bool = False) -> list[dict[str, Any]]:
    with db.connect() as conn:
        if include_ack:
            rows = conn.execute("SELECT * FROM alerts ORDER BY created_at DESC LIMIT 100").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM alerts WHERE acknowledged = 0 ORDER BY created_at DESC LIMIT 100"
            ).fetchall()
    return [
        {
            "id": r["id"],
            "severity": r["severity"],
            "source": r["source"],
            "title": r["title"],
            "message": r["message"],
            "acknowledged": bool(r["acknowledged"]),
            "created_at": r["created_at"],
            "acknowledged_at": r["acknowledged_at"],
        }
        for r in rows
    ]


def _notify_telegram_sync(title: str, message: str, severity: str) -> None:
    s = get_settings()
    if not s.alert_telegram_bot_token.strip() or not s.alert_telegram_chat_id.strip():
        return
    try:
        text = f"[{severity.upper()}] {s.server_name} — {title}\n{message}"
        httpx.post(
            f"https://api.telegram.org/bot{s.alert_telegram_bot_token.strip()}/sendMessage",
            json={"chat_id": s.alert_telegram_chat_id.strip(), "text": text},
            timeout=4.0,
        )
    except Exception:
        pass


def create_alert(
    severity: str, source: str, title: str, message: str
) -> dict[str, Any]:
    """Create a deduplicated active alert."""
    now = utc_now_iso()
    with db.connect() as conn:
        existing = conn.execute(
            "SELECT * FROM alerts WHERE source = ? AND title = ? AND acknowledged = 0",
            (source, title),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE alerts SET message = ?, severity = ? WHERE id = ?",
                (message, severity, existing["id"]),
            )
            return {
                "id": existing["id"],
                "severity": severity,
                "source": source,
                "title": title,
                "message": message,
                "acknowledged": False,
                "created_at": existing["created_at"],
                "acknowledged_at": None,
            }

        aid = f"alt-{uuid.uuid4().hex[:8]}"
        conn.execute(
            """INSERT INTO alerts (id, severity, source, title, message, acknowledged, created_at)
               VALUES (?, ?, ?, ?, ?, 0, ?)""",
            (aid, severity, source, title, message, now),
        )
    _notify_telegram_sync(title, message, severity)
    return {
        "id": aid,
        "severity": severity,
        "source": source,
        "title": title,
        "message": message,
        "acknowledged": False,
        "created_at": now,
        "acknowledged_at": None,
    }


def acknowledge_alert(alert_id: str) -> bool:
    with db.connect() as conn:
        cur = conn.execute(
            "UPDATE alerts SET acknowledged = 1, acknowledged_at = ? WHERE id = ?",
            (utc_now_iso(), alert_id),
        )
        return cur.rowcount > 0


def evaluate_system_alerts() -> list[dict[str, Any]]:
    """Evaluate hardware thresholds, backup failures, and container health."""
    generated: list[dict[str, Any]] = []
    snap = get_system_snapshot()

    ssd_pct = snap["storage"]["percent"]
    if ssd_pct >= 90.0:
        generated.append(
            create_alert("critical", "storage", "Spazio SSD critico", f"SSD al {ssd_pct}% ({snap['storage']['free_gb']} GB liberi)")
        )
    elif ssd_pct >= 80.0:
        generated.append(
            create_alert("warning", "storage", "Spazio SSD elevato", f"SSD al {ssd_pct}% ({snap['storage']['free_gb']} GB liberi)")
        )

    ram_pct = snap["memory"]["percent"]
    if ram_pct >= 88.0:
        generated.append(
            create_alert("warning", "memory", "RAM 16 GB quasi satura", f"Utilizzo RAM al {ram_pct}% ({snap['memory']['available_gb']} GB liberi)")
        )

    temp = snap["cpu"].get("temp_c")
    if temp is not None and temp >= 84.0:
        generated.append(
            create_alert("critical", "thermal", "Temperatura CPU elevata", f"Ryzen 5 7640HS a {temp}°C")
        )

    if not is_demo_mode():
        docker_info = docker_service.list_containers(include_stats=False)
        for c in docker_info.get("containers", []):
            if c["status"] in {"exited", "dead"} and c["name"] != "web-portfolio-api":
                generated.append(
                    create_alert("warning", f"docker:{c['name']}", f"Container {c['name']} fermo", f"Stato: {c['state_text']}")
                )

    for b in store.list_backups():
        if b.get("last_status") == "failed":
            generated.append(
                create_alert("critical", f"backup:{b['id']}", f"Backup fallito: {b['name']}", "Controlla i log del job di backup.")
            )

    return generated
