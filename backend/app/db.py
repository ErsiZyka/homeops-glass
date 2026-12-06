"""SQLite ACID persistence layer with schema migrations and audit log."""

from __future__ import annotations

import json
import platform
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import get_settings


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_iso_utc(raw: str) -> datetime | None:
    try:
        clean = raw.strip()
        if clean.endswith("Z"):
            clean = clean[:-1] + "+00:00"
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def _is_demo_env() -> bool:
    cfg = get_settings()
    if cfg.demo_mode == "true":
        return True
    if cfg.demo_mode == "false":
        return False
    return platform.system().lower() != "linux"


class Database:
    """Thread-safe SQLite database wrapper using WAL mode and explicit migrations."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._override_path = db_path
        self._initialized_paths: set[str] = set()

    @property
    def db_path(self) -> Path:
        if self._override_path is not None:
            self._override_path.parent.mkdir(parents=True, exist_ok=True)
            return self._override_path
        return get_settings().resolved_data_dir / "mi9_control.db"

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        path = self.db_path
        with self._lock:
            conn = sqlite3.connect(str(path), timeout=15.0, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.execute("PRAGMA busy_timeout=15000;")
            key = str(path.resolve())
            if key not in self._initialized_paths:
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA synchronous=NORMAL;")
                conn.execute("PRAGMA wal_autocheckpoint=1000;")
                self._migrate_and_seed(conn)
                self._initialized_paths.add(key)
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _migrate_and_seed(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                slug TEXT UNIQUE NOT NULL,
                type TEXT NOT NULL,
                runtime TEXT NOT NULL,
                path TEXT NOT NULL,
                url TEXT NOT NULL DEFAULT '',
                coolify_uuid TEXT NOT NULL DEFAULT '',
                docker_container TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'running',
                deployed_by TEXT NOT NULL DEFAULT 'agent',
                version TEXT NOT NULL DEFAULT 'v1',
                previous_version TEXT NOT NULL DEFAULT '',
                release_history_json TEXT NOT NULL DEFAULT '[]',
                env_encrypted TEXT NOT NULL DEFAULT '',
                ports_json TEXT NOT NULL DEFAULT '[]',
                health_url TEXT NOT NULL DEFAULT '',
                resource_limits_json TEXT NOT NULL DEFAULT '{}',
                last_health_at TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS workloads (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                runtime TEXT NOT NULL,
                target TEXT NOT NULL,
                schedule TEXT NOT NULL DEFAULT 'Manuale',
                schedule_cron TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'idle',
                last_run TEXT,
                auto_restart INTEGER NOT NULL DEFAULT 0,
                pid INTEGER,
                last_exit_code INTEGER,
                env_encrypted TEXT NOT NULL DEFAULT '',
                resource_limits_json TEXT NOT NULL DEFAULT '{}',
                logs_json TEXT NOT NULL DEFAULT '[]'
            );

            CREATE TABLE IF NOT EXISTS backups (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                database_type TEXT NOT NULL,
                strategy TEXT NOT NULL DEFAULT 'postgres_docker',
                target TEXT NOT NULL DEFAULT '',
                schedule TEXT NOT NULL DEFAULT 'Manuale',
                schedule_cron TEXT NOT NULL DEFAULT '',
                last_run TEXT,
                last_status TEXT NOT NULL DEFAULT 'idle',
                last_size_mb REAL NOT NULL DEFAULT 0.0,
                retention_days INTEGER NOT NULL DEFAULT 14
            );

            CREATE TABLE IF NOT EXISTS backup_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                backup_id TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                status TEXT NOT NULL,
                size_mb REAL NOT NULL,
                duration_s REAL NOT NULL,
                artifact_path TEXT NOT NULL DEFAULT '',
                message TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (backup_id) REFERENCES backups(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS quick_links (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                url TEXT NOT NULL,
                category TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS hardware_checklist (
                id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                expected TEXT NOT NULL,
                verified INTEGER NOT NULL DEFAULT 0,
                notes TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS agent_tokens (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                token_hash TEXT UNIQUE NOT NULL,
                prefix TEXT NOT NULL,
                scopes_json TEXT NOT NULL,
                expires_at TEXT,
                revoked INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                last_used_at TEXT
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                actor TEXT NOT NULL,
                actor_type TEXT NOT NULL,
                action TEXT NOT NULL,
                resource TEXT NOT NULL,
                status TEXT NOT NULL,
                ip TEXT NOT NULL DEFAULT '',
                details_json TEXT NOT NULL DEFAULT '{}'
            );

            CREATE TABLE IF NOT EXISTS alerts (
                id TEXT PRIMARY KEY,
                severity TEXT NOT NULL,
                source TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                acknowledged INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                acknowledged_at TEXT
            );

            CREATE TABLE IF NOT EXISTS telemetry_samples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                time_label TEXT NOT NULL,
                cpu REAL NOT NULL,
                ram REAL NOT NULL,
                igpu REAL NOT NULL,
                net_rx REAL NOT NULL,
                net_tx REAL NOT NULL,
                temp REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ssh_profiles (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                host TEXT NOT NULL,
                port INTEGER NOT NULL DEFAULT 22,
                username TEXT NOT NULL,
                auth_type TEXT NOT NULL DEFAULT 'key_path',
                secret_encrypted TEXT NOT NULL DEFAULT '',
                known_hosts_policy TEXT NOT NULL DEFAULT 'tofu',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS step_up_tokens (
                jti TEXT PRIMARY KEY,
                username TEXT NOT NULL,
                action TEXT NOT NULL,
                resource TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS revoked_jwts (
                jti TEXT PRIMARY KEY,
                expires_at TEXT NOT NULL
            );
            """
        )
        # Safe additive migrations for existing SQLite files
        self._ensure_column(conn, "agent_tokens", "allowed_slugs_json", "TEXT NOT NULL DEFAULT '[]'")
        self._ensure_column(conn, "workloads", "desired_state", "TEXT NOT NULL DEFAULT 'stopped'")
        self._ensure_column(conn, "workloads", "pid_create_time", "REAL DEFAULT NULL")
        self._ensure_column(conn, "backup_runs", "sha256", "TEXT NOT NULL DEFAULT ''")
        conn.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_logs(timestamp);
            CREATE INDEX IF NOT EXISTS idx_audit_actor ON audit_logs(actor, action);
            CREATE INDEX IF NOT EXISTS idx_alerts_ack ON alerts(acknowledged, created_at);
            CREATE INDEX IF NOT EXISTS idx_backup_runs_bid ON backup_runs(backup_id, id);
            """
        )
        applied = conn.execute("SELECT version FROM schema_migrations WHERE version = 1").fetchone()
        if not applied:
            conn.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (1, ?)",
                (utc_now_iso(),),
            )
        self._seed_defaults(conn)

    @staticmethod
    def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
        cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")

    def _seed_defaults(self, conn: sqlite3.Connection) -> None:
        now = utc_now_iso()
        demo = _is_demo_env()
        if conn.execute("SELECT COUNT(*) FROM hardware_checklist").fetchone()[0] == 0:
            items = [
                ("ram-type-freq", "Tipologia e frequenza RAM", "Verificare DDR5 / LPDDR5 e frequenza (es. 5600 MT/s, dual-channel)", 0, ""),
                ("ethernet-ports", "Porte Ethernet e velocità", "Verificare numero porte RJ45 e velocità (1 GbE / 2.5 GbE)", 0, ""),
                ("wifi-bt", "Connettività Wi-Fi / Bluetooth", "Verificare chipset (es. Wi-Fi 6 / 6E) o disattivazione per uso LAN 24/7", 0, ""),
                ("m2-slots", "Numero slot M.2 disponibili", "Verificare slot NVMe liberi per eventuale SSD secondario dati/backup", 0, ""),
                ("max-expansion", "Capacità massima espansione RAM/SSD", "Verificare limite RAM (es. 64 GB SO-DIMM) e supporto SSD 2/4 TB", 0, ""),
            ]
            conn.executemany(
                "INSERT INTO hardware_checklist (id, label, expected, verified, notes) VALUES (?, ?, ?, ?, ?)",
                items,
            )

        if demo and conn.execute("SELECT COUNT(*) FROM quick_links").fetchone()[0] == 0:
            links = [
                ("link-coolify", "Coolify Pannello", "http://localhost:8000", "Coolify", "Pannello deploy container, domini e SSL"),
                ("link-api", "API Gateway / Docs", "http://localhost:8088/api/docs", "API", "Documentazione OpenAPI MI9 Control"),
                ("link-web", "Sito Web Principale", "http://localhost:3000", "Siti Web", "Frontend pubblico ospitato sul Mini PC"),
            ]
            conn.executemany(
                "INSERT INTO quick_links (id, name, url, category, description) VALUES (?, ?, ?, ?, ?)",
                links,
            )

        if conn.execute("SELECT COUNT(*) FROM backups").fetchone()[0] == 0:
            if demo:
                backups = [
                    ("bkp-postgres", "PostgreSQL Principale", "PostgreSQL 16", "postgres_docker", "postgres-main", "03:00 ogni giorno", "0 3 * * *", now, "success", 184.6, 14),
                    ("bkp-coolify", "Configurazione & Dati MI9", "SQLite + Progetti", "sqlite_platform", "mi9_control.db", "03:30 ogni giorno", "30 3 * * *", now, "success", 12.4, 30),
                    ("bkp-projects", "Archivio Progetti /srv/projects", "Tar Gzip", "tar_dir", "projects_dir", "Ogni notte 04:00", "0 4 * * *", now, "success", 42.0, 7),
                ]
            else:
                backups = [
                    ("bkp-postgres", "PostgreSQL Principale", "PostgreSQL 16", "postgres_docker", "postgres-main", "03:00 ogni giorno", "0 3 * * *", None, "idle", 0.0, 14),
                    ("bkp-coolify", "Configurazione & Dati MI9", "SQLite Platform", "sqlite_platform", "mi9_control.db", "03:30 ogni giorno", "30 3 * * *", None, "idle", 0.0, 30),
                    ("bkp-projects", "Archivio Progetti /srv/projects", "Tar Gzip", "tar_dir", "projects_dir", "Ogni notte 04:00", "0 4 * * *", None, "idle", 0.0, 7),
                ]
            conn.executemany(
                """INSERT INTO backups (id, name, database_type, strategy, target, schedule, schedule_cron, last_run, last_status, last_size_mb, retention_days)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                backups,
            )
            if demo:
                conn.execute(
                    "INSERT INTO backup_runs (backup_id, timestamp, status, size_mb, duration_s, artifact_path, message) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("bkp-postgres", now, "success", 184.6, 11.2, "", "Backup iniziale registrato"),
                )

        if demo and conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0:
            projects = [
                ("proj-portfolio", "Sito Portfolio & API", "portfolio-web", "web", "coolify", "/srv/projects/portfolio-web", "http://localhost:3000", "app-portfolio-web", "web-portfolio-api", "running", "coolify", "v1", "", json.dumps([{"version": "v1", "timestamp": now, "deployed_by": "coolify"}]), "", "[]", "", "{}", now, now, now, "Sito web personale e backend FastAPI pubblicati tramite Coolify."),
                ("proj-tg-alert", "Bot Alert Server", "tg-bot-server", "telegram_bot", "docker", "/srv/projects/tg-bot-server", "", "", "tg-bot-server", "running", "agent", "v1", "", json.dumps([{"version": "v1", "timestamp": now, "deployed_by": "agent"}]), "", "[]", "", "{}", now, now, now, "Bot Telegram 24/7 per alert CPU, temperature e spazio SSD su MI9."),
                ("proj-nightly-bkp", "Pipeline Backup Notturno", "backup-nightly", "python_script", "script", "/srv/projects/backup-nightly", "", "", "", "idle", "agent", "v1", "", json.dumps([{"version": "v1", "timestamp": now, "deployed_by": "agent"}]), "", "[]", "", "{}", now, now, now, "Script Python automatizzato per dump PostgreSQL e volumi locali."),
            ]
            conn.executemany(
                """INSERT INTO projects (id, name, slug, type, runtime, path, url, coolify_uuid, docker_container, status, deployed_by, version, previous_version, release_history_json, env_encrypted, ports_json, health_url, resource_limits_json, last_health_at, created_at, updated_at, description)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                projects,
            )

        if demo and conn.execute("SELECT COUNT(*) FROM workloads").fetchone()[0] == 0:
            workloads = [
                ("tg-bot-server", "Bot Alert Server", "telegram_bot", "docker", "tg-bot-server", "Sempre attivo (24/7)", "", "Notifiche Telegram su CPU, temp, SSD e container.", "running", now, 1, None, None, "", "{}", json.dumps(["[INFO] Connesso alle API Telegram", "[OK] Heartbeat attivo"])),
                ("tg-bot-ai", "Bot Assistente AI", "telegram_bot", "docker", "tg-bot-ai", "Sempre attivo (24/7)", "", "Bot Telegram collegato a Ollama locale.", "running", now, 1, None, None, "", "{}", json.dumps(["[INFO] Endpoint Ollama configurato"])),
                ("py-backup-db", "Backup DB Notturno", "python_script", "script", "scripts/backup_nightly.py", "Ogni notte 03:00", "0 3 * * *", "Dump compresso PostgreSQL + volumi bot.", "idle", now, 0, None, 0, "", "{}", json.dumps(["[OK] Ultimo run verificato"])),
                ("py-monitor-api", "Monitor Siti & API", "automation", "systemd", "mi9-site-monitor.service", "Ogni 5 minuti", "", "Controlla endpoint HTTP/HTTPS e latenza API.", "running", now, 1, None, None, "", "{}", json.dumps(["[OK] Monitoraggio servizi attivo"])),
            ]
            conn.executemany(
                """INSERT INTO workloads (id, name, category, runtime, target, schedule, schedule_cron, description, status, last_run, auto_restart, pid, last_exit_code, env_encrypted, resource_limits_json, logs_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                workloads,
            )

    def record_audit(
        self,
        actor: str,
        actor_type: str,
        action: str,
        resource: str,
        status: str = "ok",
        ip: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO audit_logs (timestamp, actor, actor_type, action, resource, status, ip, details_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    utc_now_iso(),
                    actor,
                    actor_type,
                    action,
                    resource,
                    status,
                    ip,
                    json.dumps(details or {}, ensure_ascii=False),
                ),
            )

    def list_audit_logs(
        self, limit: int = 100, actor: str = "", action: str = ""
    ) -> list[dict[str, Any]]:
        with self.connect() as conn:
            clauses = []
            params: list[Any] = []
            if actor:
                clauses.append("actor LIKE ?")
                params.append(f"%{actor}%")
            if action:
                clauses.append("action LIKE ?")
                params.append(f"%{action}%")
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"SELECT * FROM audit_logs {where} ORDER BY id DESC LIMIT ?",
                (*params, limit),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "timestamp": r["timestamp"],
                "actor": r["actor"],
                "actor_type": r["actor_type"],
                "action": r["action"],
                "resource": r["resource"],
                "status": r["status"],
                "ip": r["ip"],
                "details": json.loads(r["details_json"] or "{}"),
            }
            for r in rows
        ]

    def push_telemetry(self, point: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO telemetry_samples (timestamp, time_label, cpu, ram, igpu, net_rx, net_tx, temp)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    utc_now_iso(),
                    point["time"],
                    float(point["cpu"]),
                    float(point["ram"]),
                    float(point["igpu"]),
                    float(point["net_rx"]),
                    float(point["net_tx"]),
                    float(point["temp"]),
                ),
            )
            conn.execute(
                "DELETE FROM telemetry_samples WHERE id <= (SELECT MAX(id) - 2000 FROM telemetry_samples)"
            )

    def get_telemetry_history(self, limit: int = 60) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT time_label, cpu, ram, igpu, net_rx, net_tx, temp FROM telemetry_samples ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "time": r["time_label"],
                "cpu": r["cpu"],
                "ram": r["ram"],
                "igpu": r["igpu"],
                "net_rx": r["net_rx"],
                "net_tx": r["net_tx"],
                "temp": r["temp"],
            }
            for r in reversed(rows)
        ]

    def create_agent_token(
        self,
        name: str,
        token_hash: str,
        prefix: str,
        scopes: list[str],
        expires_at: str | None = None,
        allowed_slugs: list[str] | None = None,
    ) -> dict[str, Any]:
        tid = f"tok-{uuid.uuid4().hex[:8]}"
        now = utc_now_iso()
        slugs = [s.strip().lower() for s in (allowed_slugs or []) if s.strip()]
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO agent_tokens (id, name, token_hash, prefix, scopes_json, allowed_slugs_json, expires_at, revoked, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)""",
                (tid, name, token_hash, prefix, json.dumps(scopes), json.dumps(slugs), expires_at, now),
            )
        return {
            "id": tid,
            "name": name,
            "prefix": prefix,
            "scopes": scopes,
            "allowed_slugs": slugs,
            "expires_at": expires_at,
            "revoked": False,
            "created_at": now,
            "last_used_at": None,
        }

    def list_agent_tokens(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM agent_tokens ORDER BY created_at DESC").fetchall()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "prefix": r["prefix"],
                "scopes": json.loads(r["scopes_json"]),
                "allowed_slugs": json.loads(r["allowed_slugs_json"] or "[]"),
                "expires_at": r["expires_at"],
                "revoked": bool(r["revoked"]),
                "created_at": r["created_at"],
                "last_used_at": r["last_used_at"],
            }
            for r in rows
        ]

    def find_active_agent_token(self, token_hash: str) -> dict[str, Any] | None:
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat(timespec="seconds")
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_tokens WHERE token_hash = ? AND revoked = 0",
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            exp = row["expires_at"]
            if exp:
                exp_dt = _parse_iso_utc(exp)
                if exp_dt is None or exp_dt < now_dt:
                    return None
            last_used = _parse_iso_utc(row["last_used_at"] or "")
            if last_used is None or (now_dt - last_used).total_seconds() >= 60:
                conn.execute(
                    "UPDATE agent_tokens SET last_used_at = ? WHERE id = ?",
                    (now_iso, row["id"]),
                )
            return {
                "id": row["id"],
                "name": row["name"],
                "scopes": json.loads(row["scopes_json"]),
                "allowed_slugs": json.loads(row["allowed_slugs_json"] or "[]"),
            }

    def revoke_agent_token(self, token_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("UPDATE agent_tokens SET revoked = 1 WHERE id = ?", (token_id,))
            return cur.rowcount > 0

    def store_step_up_token(
        self, jti: str, username: str, action: str, resource: str, expires_at: str
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO step_up_tokens (jti, username, action, resource, expires_at, used)
                   VALUES (?, ?, ?, ?, ?, 0)""",
                (jti, username, action, resource, expires_at),
            )

    def consume_step_up_token(self, jti: str, username: str, action: str, resource: str) -> bool:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT expires_at FROM step_up_tokens WHERE jti = ? AND username = ? AND action = ? AND resource = ? AND used = 0",
                (jti, username, action, resource),
            ).fetchone()
            if row is None:
                return False
            exp_dt = _parse_iso_utc(row["expires_at"])
            if exp_dt is None or exp_dt < datetime.now(timezone.utc):
                return False
            cur = conn.execute(
                "UPDATE step_up_tokens SET used = 1 WHERE jti = ? AND used = 0",
                (jti,),
            )
            return cur.rowcount == 1

    def revoke_jwt(self, jti: str, expires_at: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO revoked_jwts (jti, expires_at) VALUES (?, ?)",
                (jti, expires_at),
            )

    def is_jwt_revoked(self, jti: str) -> bool:
        with self.connect() as conn:
            row = conn.execute("SELECT 1 FROM revoked_jwts WHERE jti = ?", (jti,)).fetchone()
            return row is not None

    def checkpoint_wal(self) -> None:
        with self.connect() as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

    def prune_old_records(self) -> dict[str, int]:
        """Enforce table retention to prevent unbounded SQLite growth on 256 GB NVMe."""
        now_dt = datetime.now(timezone.utc)
        audit_cutoff = (now_dt - timedelta(days=90)).isoformat(timespec="seconds")
        alert_cutoff = (now_dt - timedelta(days=30)).isoformat(timespec="seconds")
        now_iso = now_dt.isoformat(timespec="seconds")
        deleted: dict[str, int] = {}
        with self.connect() as conn:
            c1 = conn.execute("DELETE FROM audit_logs WHERE timestamp < ?", (audit_cutoff,))
            c1b = conn.execute(
                "DELETE FROM audit_logs WHERE id <= (SELECT MAX(id) - 50000 FROM audit_logs)"
            )
            deleted["audit_logs"] = c1.rowcount + c1b.rowcount
            c2 = conn.execute(
                "DELETE FROM alerts WHERE acknowledged = 1 AND COALESCE(acknowledged_at, created_at) < ?",
                (alert_cutoff,),
            )
            deleted["alerts"] = c2.rowcount
            c3 = conn.execute("DELETE FROM step_up_tokens WHERE expires_at < ?", (now_iso,))
            deleted["step_up_tokens"] = c3.rowcount
            c4 = conn.execute("DELETE FROM revoked_jwts WHERE expires_at < ?", (now_iso,))
            deleted["revoked_jwts"] = c4.rowcount
            c5 = conn.execute(
                """DELETE FROM backup_runs WHERE id NOT IN (
                       SELECT id FROM (
                           SELECT id, ROW_NUMBER() OVER (PARTITION BY backup_id ORDER BY id DESC) AS rn
                           FROM backup_runs
                       ) WHERE rn <= 100
                   )"""
            )
            deleted["backup_runs"] = c5.rowcount
        return deleted


db = Database()
