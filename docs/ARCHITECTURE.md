# Architettura Tecnica — MI9 Control

## 1. Panoramica Architetturale
MI9 Control è una piattaforma unificata composta da:
- **Backend FastAPI (`backend/app/`)**: API REST, WebSocket (`/ws/telemetry`, `/ws/terminal`), scheduler `APScheduler`, client Docker SDK, client HTTP Coolify API v1, client Ollama, client SSH asincrono (`asyncssh`), motore Alert e persistenza ACID su SQLite (`WAL`).
- **Frontend React SPA (`frontend/src/`)**: interfaccia web dark traslucida costruita con React 18, TypeScript, Tailwind CSS v3, Recharts e `xterm.js`.
- **Interfaccia Agenti AI**:
  - Endpoint autonomi `/api/agent/*` protetti da token revocabili con scope granulari (`X-MI9-Key`).
  - Server MCP dedicato (`mcp_server/mi9_mcp_server.py`, `mcp==2.3.0`, `MCPServer`).
  - CLI standalone (`cli/mi9ctl.py`).

---

## 2. Persistenza & Modello Dati (`backend/app/db.py`)
Database SQLite in `${DATA_DIR}/mi9_control.db` (`PRAGMA journal_mode=WAL`, migrazioni tracciate in `schema_migrations`):
- `projects`: slug, tipo, runtime, versione attiva e precedente, cronologia release, porte, `health_url`, limiti risorse, `.env` cifrato (`Fernet`).
- `workloads`: bot Telegram, script Python, automazioni (`schedule_cron`, `pid`, `last_exit_code`, `auto_restart`, `logs_json`).
- `backups` & `backup_runs`: job tipizzati (`postgres_docker`, `sqlite_platform`, `tar_dir`) e storico esecuzioni/ripristini.
- `agent_tokens`: hash SHA-256 dei token, prefisso visibile, scope JSON, scadenza, stato revoca.
- `audit_logs`: tracciamento completo di login, fallimenti, azioni admin, terminale SSH e chiamate agenti.
- `alerts`: alert deduplicati su soglie risorse, crash e fallimenti deploy/backup.
- `ssh_profiles`: profili SSH con segreti cifrati via `Fernet`.
- `telemetry_samples`: ultimi 2000 campioni di telemetria.

---

## 3. Sicurezza & Isolamento
- **Fail-closed (`DEMO_MODE=false`)**: rifiuta l'avvio se `ADMIN_PASSWORD`/`SECRET_KEY`/`AGENT_API_KEY` usano valori predefiniti.
- **Autenticazione admin**: `scrypt` salted hash + JWT `HS256` in cookie `HttpOnly`, rate limiter sliding-window (`10` fallimenti / `5` min -> `HTTP 429`).
- **WebSocket sicuri**: autenticazione tramite cookie `HttpOnly` o ticket monouso (`POST /api/auth/ws-ticket`, TTL 30s), nessun JWT in query string.
- **File Manager & Upload**: risoluzione canonica dei symlink e confinamento rigido entro `ALLOWED_FILE_ROOTS`, protezione anti zip-slip sugli archivi `.tar.gz`/`.zip`.
- **Operazioni distruttive**: richiedono esplicitamente header `X-MI9-Confirm: true` (delete file, signal processo, restore backup/snapshot).

---

## 4. Flusso Autonomo Agenti AI
1. `GET /api/agent/server-profile` (`server:read`) -> risorse libere e porte occupate.
2. `POST /api/agent/projects/{slug}/upload` (`files:write`) -> estrazione in `releases/<version>` + analisi automatica stack.
3. `PUT /api/agent/projects/{slug}/env` (`env:write`) -> cifratura SQLite + `.env` `0600`.
4. `POST /api/agent/projects/{slug}/deploy` (`projects:deploy`) -> avvio + verifica healthcheck + rollback automatico a `previous_version` se fallisce.
5. `POST /api/agent/projects/{slug}/rollback` (`projects:rollback`) -> rollback esplicito.
