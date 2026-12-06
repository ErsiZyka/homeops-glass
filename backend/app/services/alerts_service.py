"""System & workload alerting engine with SQLite persistence, redaction, and async-safe Telegram push."""

from __future__ import annotations

import logging
import threading
import uuid
from typing import Any

import httpx

from app.config import get_settings
from app.db import db, utc_now_iso
from app.security import redact_secrets
from app.services import docker_service
from app.services.system_monitor import get_system_snapshot, is_demo_mode
from app.store import store

logger = logging.getLogger("mi9.alerts")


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


def _notify_telegram_async(title: str, message: str, severity: str) -> None:
    s = get_settings()
    bot_tok = s.alert_telegram_bot_token.strip()
    chat_id = s.alert_telegram_chat_id.strip()
    if not bot_tok or not chat_id:
        return

    def _send() -> None:
        try:
            text = f"[{severity.upper()}] {s.server_name} — {title}\n{redact_secrets(message)}"
            resp = httpx.post(
                f"https://api.telegram.org/bot{bot_tok}/sendMessage",
                json={"chat_id": chat_id, "text": text},
                timeout=4.0,
            )
            if resp.status_code >= 400:
                logger.warning("Telegram alert push failed HTTP %s", resp.status_code)
        except Exception as exc:
            logger.warning("Telegram alert push error: %s", redact_secrets(str(exc)))

    threading.Thread(target=_send, name="mi9-tg-alert", daemon=True).start()


def create_alert(
    severity: str, source: str, title: str, message: str
) -> dict[str, Any]:
    """Create a deduplicated active alert with automatic secret redaction."""
    now = utc_now_iso()
    clean_msg = redact_secrets(message)
    clean_title = redact_secrets(title)
    with db.connect() as conn:
        existing = conn.execute(
            "SELECT * FROM alerts WHERE source = ? AND title = ? AND acknowledged = 0",
            (source, clean_title),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE alerts SET message = ?, severity = ? WHERE id = ?",
                (clean_msg, severity, existing["id"]),
            )
            return {
                "id": existing["id"],
                "severity": severity,
                "source": source,
                "title": clean_title,
                "message": clean_msg,
                "acknowledged": False,
                "created_at": existing["created_at"],
                "acknowledged_at": None,
            }

        aid = f"alt-{uuid.uuid4().hex[:8]}"
        conn.execute(
            """INSERT INTO alerts (id, severity, source, title, message, acknowledged, created_at)
               VALUES (?, ?, ?, ?, ?, 0, ?)""",
            (aid, severity, source, clean_title, clean_msg, now),
        )
    _notify_telegram_async(clean_title, clean_msg, severity)
    return {
        "id": aid,
        "severity": severity,
        "source": source,
        "title": clean_title,
        "message": clean_msg,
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
            if c["status"] in {"exited", "dead"}:
                generated.append(
                    create_alert("warning", f"docker:{c['name']}", f"Container {c['name']} fermo", f"Stato: {c['state_text']}")
                )

    for b in store.list_backups():
        if b.get("last_status") == "failed":
            generated.append(
                create_alert("critical", f"backup:{b['id']}", f"Backup fallito: {b['name']}", "Controlla i log del job di backup.")
            )

    return generated
