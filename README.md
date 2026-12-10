# OpsDeck — Self-Hosted Linux Control Panel & AI Agent Deploy Hub

A centralized self-hosted control panel for managing any **24/7 home server, Mini PC, or Linux/Ubuntu VPS** from a single secure interface, with native integration for external AI coding agents via **MCP**, **CLI**, and **REST API**.

![OpsDeck Overview Dashboard](docs/screenshots/overview.png)

> You can customize the displayed node name in `.env` via `SERVER_NAME` (internal CLI/MCP compatibility prefixes `mi9_*` and `mi9ctl` are kept intact for backwards compatibility).

## Overview

**OpsDeck** unifies everything that normally requires a dozen separate tools (Coolify, multiple SSH terminals, system monitors, file managers, systemd controls, background scripts/bots, and database backups) into one lightweight, hardened web panel:

1. **Unified Server Administration**: live telemetry for CPU, RAM, storage, integrated GPU, and network over WebSockets, Docker containers, Coolify applications/services/databases, multi-tab interactive SSH terminal, jailed file manager, `systemd` units, local AI models (Ollama), WAL-safe backups with SHA-256 verification, and resource/crash alerts with optional Telegram notifications.
2. **Operational Hub for External AI Coding Agents (MCP + CLI + REST API)**: connect agents such as Codex, OpenCode, PI Code Agent, or DeepSeek via the dedicated MCP server (`mcp_server/mi9_mcp_server.py`) and scoped, revocable tokens, then ask: *"Transfer this project to my server, configure it, and start it."* The agent inspects free resources and ports, analyzes local dependencies, uploads the archive, encrypts `.env` secrets, performs versioned deployments with healthchecks and automatic rollback, and registers the service in the dashboard.

---

## Key Features
- **Live Hardware Telemetry & Diagnostics**: per-thread CPU, RAM, disk usage, integrated GPU metrics (`/sys/class/drm`), network traffic, WebSocket uptime updates, dynamic host hardware detection, and a live **System Diagnostics** panel (`/api/agent/doctor`).
- **Multi-Tab SSH Terminal (`xterm.js` + `asyncssh`)**: multiple interactive sessions to Linux/SSH hosts with encrypted profiles at rest, TOFU/strict `known_hosts` verification, and a 1-click **Test SSH** action.
- **Confined File Manager**: browse, create inline files, upload, download, edit inline, create directories, and delete safely within allowed roots (`ALLOWED_FILE_ROOTS`), keeping `.env`, SSH keys, and backups isolated from AI agents.
- **Processes & Systemd Services**: `psutil` process inspection, signal actions protected by Step-Up password confirmation, `systemd` unit controls, and `journalctl` log streaming.
- **Coolify Integration & Project `.env` Editor**: manage Coolify applications, services, and databases, trigger deployments, view live logs, update Coolify env vars, and edit encrypted project `.env` values directly from project cards.
- **Docker, Bots & Persistent Scripts**: start/stop/inspect Docker containers (with agent label isolation) and run persistent or scheduled (`APScheduler`) Telegram bots and Python/Node/React apps with memory caps, 10 MB log rotation, exponential-backoff auto-restart, and boot reconciliation.
- **Local AI (Ollama)**: monitor memory headroom, unload models from RAM, and run quick prompt checks.
- **Databases, Backup CRUD, Snapshots & Alerts**: create, run, delete, and restore PostgreSQL, SQLite, and project tarball backups with `APScheduler` cron jobs and SHA-256 checksums, platform snapshots, automatic resource/crash alerts, and optional Telegram notifications.
- **Multi-Layer Security**: `scrypt` password hashing, `HttpOnly` session cookies, CSRF and `Origin` validation, JWT revocation on logout, single-use **Step-Up** authorization for destructive operations, scoped revocable agent tokens with per-slug ACLs, and a persistent **Audit Log**.

## Screenshots

| Coolify & Managed Projects | Multi-Tab SSH Terminal |
| --- | --- |
| ![Coolify and Managed Projects](docs/screenshots/coolify-projects.png) | ![Multi-Tab SSH Terminal](docs/screenshots/terminal.png) |

| Security & AI Agent Hub (MCP) | Databases, Backups & Snapshots |
| --- | --- |
| ![Security and AI Agent Hub](docs/screenshots/security-agents.png) | ![Databases, Backups and Snapshots](docs/screenshots/backups.png) |

## How It Works
1. **Deploy once on Ubuntu**: run `install_ubuntu.sh`; the installer detects any existing Docker/Coolify setup without disturbing it, generates unique secrets, and starts the control panel on a free port (default `8088`).
2. **Manage everything from the browser**: sign in with the generated credentials to monitor CPU/RAM/SSD, open multiple SSH terminals, edit files, control Docker containers, Coolify apps, and bots/scripts, and schedule backups.
3. **Connect your AI Coding Agents**: generate a revocable **Agent Token** under *Security & Agents* with least-privilege scopes and copy a ready-to-use MCP config. When you tell your agent *"Deploy this project to my server and start it"*, it checks free ports and RAM, uploads the bundle, encrypts `.env`, launches the service with healthcheck/rollback protection, and surfaces it in the dashboard.

---

## 1. Windows Transfer & Ubuntu Server Installation

If you develop on Windows and want to transfer and install OpsDeck onto your Ubuntu server:
```powershell
.\scripts\transfer_to_mi9.ps1 -TargetHost <SERVER_IP> -User ubuntu -RunInstall
```

Or install directly on your Ubuntu Server / VPS:
```bash
git clone https://github.com/ErsiZyka/opsdeck.git /opt/opsdeck
cd /opt/opsdeck
sudo bash scripts/install_ubuntu.sh
bash scripts/mi9_doctor.sh --strict
```
The installer script automatically:
1. Verifies system prerequisites (`docker`, `docker compose`, `python3`, `curl`, `openssl`, `ss`).
2. Detects existing **Coolify** and **Docker** installations without modifying or interrupting them.
3. Picks a free TCP port (default `8088`, avoiding conflicts with Coolify on `8000`).
4. Generates a random admin password (`scrypt`), `SECRET_KEY`, `AGENT_API_KEY`, and a dedicated Ed25519 SSH key (`ssh/` `0700`, `.env` `0600`).
5. Starts the control panel container with persistent state in `./data` and `/srv/projects`.

### Platform Update & Automatic Rollback
```bash
bash scripts/update_mi9.sh
```
Creates a WAL-safe pre-update SQLite snapshot, rebuilds the container image, and rolls back automatically if `/api/health` fails.

---

## 2. Local Development / Preview on Windows

On Windows, `DEMO_MODE=auto` enables Preview mode without requiring a local Docker daemon:
```powershell
copy .env.example .env
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8088
```
Optional second terminal for frontend HMR development:
```powershell
cd frontend
npm run dev
```
Default development credentials in `.env.example`: `admin` / `changeme-mi9` (in production `DEMO_MODE=false`, weak or default credentials fail startup checks).

---

## 3. Connecting External AI Coding Agents (Codex, OpenCode, PI Code Agent, DeepSeek)

1. Open **Security & Agents** in the dashboard.
2. Create a **revocable Agent Token** with only the scopes needed (`server:read`, `files:write`, `env:write`, `projects:deploy`, `projects:rollback`, `logs:read`).
3. Copy one of the ready-to-use MCP templates in [mcp_configs/](mcp_configs/) (`codex.toml`, `opencode.json`, `pi_code_agent_deepseek.json`, `generic_mcp.json`).
4. Share [AGENTS.md](AGENTS.md) with your coding agent and ask:
   > *"Transfer this project to my server, configure it, and start it."*

---

## 4. Documentation & Utility Scripts
- Architecture reference: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- AI agent operational playbook: [AGENTS.md](AGENTS.md)
- MCP server documentation: [mcp_server/README.md](mcp_server/README.md)
- Standalone CLI: [cli/mi9ctl.py](cli/mi9ctl.py) (`profile`, `doctor`, `push`, `rollback`)
- Windows -> Ubuntu transfer script: [scripts/transfer_to_mi9.ps1](scripts/transfer_to_mi9.ps1)
- Post-install diagnostics: `bash scripts/mi9_doctor.sh`
- Linux hardware audit: `sudo bash scripts/check_mi9_hardware.sh`
