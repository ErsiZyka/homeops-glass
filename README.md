# MI9 Control — Piattaforma Unificata per Mini PC MI9 (Ubuntu Server)

Pannello di amministrazione centralizzato in stile **Apple Liquid Glass** progettato per il Mini PC **MI9** (**AMD Ryzen 5 7640HS** 6C/12T, **AMD Radeon 760M**, **16 GB RAM**, **256 GB SSD**, **Ubuntu Server 24/7**).

---

## Funzionalità Principali
- **Telemetria Hardware Live**: CPU (12 thread + matrice 6C×2T), RAM 16 GB, SSD 256 GB, iGPU Radeon 760M (`/sys/class/drm`), rete e uptime in tempo reale via WebSocket.
- **Terminale SSH Multi-Tab (`xterm.js` + `asyncssh`)**: sessioni interattive multiple verso l'host Ubuntu e profili SSH cifrati a riposo.
- **File Manager Confinato**: navigazione, upload, download, editor inline, creazione cartelle ed eliminazione confermata entro root autorizzate.
- **Processi & Servizi Systemd**: ispezione processi, invio `SIGTERM` protetto, controllo unità `systemd` e log `journalctl`.
- **Integrazione Coolify Completa**: gestione applicazioni, servizi e **database**, deploy forzati, variabili d'ambiente e log.
- **Docker, Bot Telegram & Script Python**: esecuzione persistente in background (`Popen` + log dedicati + limiti memoria + `auto_restart` + cron `APScheduler`).
- **AI Locale (Ollama)**: budget memoria unificata 16 GB, unload modelli dalla RAM e playground prompt.
- **Database, Backup, Snapshot & Alert**: backup/ripristino PostgreSQL/SQLite/Progetti, snapshot piattaforma, motore alert risorse/crash + notifiche Telegram opzionali.
- **Piattaforma Agenti AI (MCP + CLI + REST)**: token revocabili con scope granulari, audit log, server MCP dedicato (`mcp_server/mi9_mcp_server.py`), CLI `cli/mi9ctl.py` e guida `AGENTS.md`.

---

## 1. Installazione Automatizzata su Ubuntu Server (Consigliata)

Esegui sul tuo Mini PC MI9 Ubuntu:
```bash
git clone <url-del-repo> /srv/projects/dashboard-server
cd /srv/projects/dashboard-server
bash scripts/install_ubuntu.sh
```
Lo script:
1. Verifica `docker`, `docker compose`, `python3`, `curl`, `openssl`, `ss`.
2. Rileva eventuali container **Coolify** e **Docker** esistenti senza toccarli.
3. Sceglie una porta libera (default `8088`, evitando conflitti con Coolify su `8000`).
4. Genera password casuale (`scrypt`), `SECRET_KEY`, `AGENT_API_KEY` e una chiave SSH Ed25519 dedicata.
5. Avvia il container `mi9-dashboard` con persistenza in `./data` e `/srv/projects`.

### Aggiornamento e Rollback Piattaforma
```bash
bash scripts/update_mi9.sh
```
Crea uno snapshot SQLite pre-update, ricostruisce l'immagine ed esegue rollback automatico se `/api/health` fallisce.

---

## 2. Sviluppo / Anteprima Locale su Windows

Su Windows `DEMO_MODE=auto` attiva la modalità Preview senza bisogno di Docker locale:
```powershell
copy .env.example .env
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8088
```
In un secondo terminale (opzionale per sviluppo frontend):
```powershell
cd frontend
npm run dev
```
Credenziali predefinite di sviluppo in `.env.example`: `admin` / `changeme-mi9` (in produzione `DEMO_MODE=false` queste credenziali vengono bloccate all'avvio).

---

## 3. Configurare i Coding Agent (Codex, OpenCode, PI Code Agent, DeepSeek)

1. Accedi alla sezione **Sicurezza & Agenti** nella dashboard.
2. Crea un **Token Agente revocabile** selezionando gli scope necessari (`server:read`, `files:write`, `env:write`, `projects:deploy`, `projects:rollback`, `logs:read`).
3. Copia una delle configurazioni pronte in [mcp_configs/](file:///c:/Users/ersi/Desktop/dashboard%20server/mcp_configs/generic_mcp.json) (`codex.toml`, `opencode.json`, `pi_code_agent_deepseek.json`).
4. Fornisci all'agente il file [AGENTS.md](file:///c:/Users/ersi/Desktop/dashboard%20server/AGENTS.md) e chiedi:
   > *"Trasferisci questo progetto sul mio server MI9, configuralo e avvialo."*

---

## 4. Documentazione & Script Utili
- Architettura tecnica: [docs/ARCHITECTURE.md](file:///c:/Users/ersi/Desktop/dashboard%20server/docs/ARCHITECTURE.md)
- Guida operativa Agenti AI: [AGENTS.md](file:///c:/Users/ersi/Desktop/dashboard%20server/AGENTS.md)
- Server MCP: [mcp_server/README.md](file:///c:/Users/ersi/Desktop/dashboard%20server/mcp_server/README.md)
- Audit Hardware MI9 su Ubuntu: `sudo bash scripts/check_mi9_hardware.sh`
