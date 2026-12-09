# MI9 Control — Piattaforma Unificata per Mini PC MI9 (Ubuntu Server)

Pannello di amministrazione centralizzato in stile **Apple Liquid Glass** progettato per il Mini PC **MI9** (**AMD Ryzen 5 7640HS** 6C/12T, **AMD Radeon 760M**, **16 GB RAM**, **256 GB SSD**, **Ubuntu Server 24/7**).

## A cosa serve

**MI9 Control** sostituisce la gestione frammentata tra pannelli diversi (Coolify, terminali SSH multipli, script cron/systemd, monitor risorse, gestori file e backup) con **un'unica piattaforma self-hosted sicura**, pensata per due scenari principali:

1. **Amministrazione centralizzata del tuo home server Ubuntu 24/7**: controllo in tempo reale di CPU/RAM/SSD/iGPU Radeon 760M, container Docker, applicazioni/servizi/database Coolify, bot Telegram e script Python persistenti, terminale SSH interattivo multi-tab, file manager confinato, modelli AI locali (Ollama), backup WAL-safe e alert con notifiche Telegram.
2. **Interfaccia operativa per Coding Agent AI esterni (MCP + CLI + REST API)**: collegando agenti come Codex, OpenCode, PI Code Agent o DeepSeek tramite server MCP (`mcp_server/mi9_mcp_server.py`) e token revocabili con scope granulari, puoi chiedere semplicemente *"Trasferisci questo progetto sul mio server MI9, configuralo e avvialo"*. L'agente ispeziona risorse e porte libere, analizza le dipendenze, carica l'archivio, cifra il `.env`, esegue deploy versionati con healthcheck, rollback automatico e registrazione automatica nella dashboard.

---

## Funzionalità Principali
- **Telemetria Hardware Live**: CPU (12 thread + matrice 6C×2T), RAM 16 GB, SSD 256 GB, iGPU Radeon 760M (`/sys/class/drm`), rete e uptime in tempo reale via WebSocket.
- **Terminale SSH Multi-Tab (`xterm.js` + `asyncssh`)**: sessioni interattive multiple verso l'host Ubuntu e profili SSH cifrati a riposo con `known_hosts` TOFU/strict.
- **File Manager Confinato**: navigazione, upload, download, editor inline, creazione cartelle ed eliminazione protetta entro root autorizzate (con isolamento da `.env`, chiavi SSH e backup per gli agenti).
- **Processi & Servizi Systemd**: ispezione processi, invio segnali protetti da conferma Step-Up, controllo unità `systemd` e log `journalctl`.
- **Integrazione Coolify Completa**: gestione applicazioni, servizi e **database**, deploy forzati, variabili d'ambiente e log.
- **Docker, Bot Telegram & Script Python**: esecuzione persistente in background (`Popen` + rotazione log 10 MB + limiti memoria + `auto_restart` con backoff e riconciliazione al boot + cron `APScheduler`).
- **AI Locale (Ollama)**: budget memoria unificata 16 GB, unload modelli dalla RAM e playground prompt.
- **Database, Backup, Snapshot & Alert**: backup/ripristino PostgreSQL/SQLite/Progetti con checksum SHA-256, snapshot piattaforma, motore alert risorse/crash + notifiche Telegram opzionali.
- **Sicurezza Multi-Livello**: password admin `scrypt`, cookie `HttpOnly` + protezione CSRF/Origin, revoca JWT su logout, autorizzazione **Step-Up** monouso con password per operazioni distruttive, token agenti revocabili a permessi granulari + ACL per slug e **Audit Log** persistente.

---

## 1. Trasferimento da Windows e Installazione Automatizzata su Ubuntu Server

Se prepari il progetto dal tuo PC Windows e vuoi trasferirlo sul Mini PC MI9:
```powershell
.\scripts\transfer_to_mi9.ps1 -TargetHost <IP_DEL_MI9> -User ubuntu -RunInstall
```

Oppure direttamente sul Mini PC MI9 Ubuntu:
```bash
git clone https://github.com/ErsiZyka/mi9-control.git /opt/mi9-control
cd /opt/mi9-control
sudo bash scripts/install_ubuntu.sh
bash scripts/mi9_doctor.sh --strict
```
Lo script di installazione:
1. Verifica prerequisiti (`docker`, `docker compose`, `python3`, `curl`, `openssl`, `ss`).
2. Rileva eventuali container **Coolify** e **Docker** esistenti senza toccarli.
3. Sceglie una porta libera (default `8088`, evitando conflitti con Coolify su `8000`).
4. Genera password casuale (`scrypt`), `SECRET_KEY`, `AGENT_API_KEY` e una chiave SSH Ed25519 dedicata (`ssh/` `0700`, `.env` `0600`).
5. Avvia il container `mi9-dashboard` con persistenza in `./data` e `/srv/projects`.

### Aggiornamento e Rollback Piattaforma
```bash
bash scripts/update_mi9.sh
```
Crea uno snapshot SQLite WAL-safe pre-update, ricostruisce l'immagine ed esegue rollback automatico se `/api/health` fallisce.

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
3. Copia una delle configurazioni pronte in [mcp_configs/](mcp_configs/) (`codex.toml`, `opencode.json`, `pi_code_agent_deepseek.json`, `generic_mcp.json`).
4. Fornisci all'agente il file [AGENTS.md](AGENTS.md) e chiedi:
   > *"Trasferisci questo progetto sul mio server MI9, configuralo e avvialo."*

---

## 4. Documentazione & Script Utili
- Architettura tecnica: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Guida operativa Agenti AI: [AGENTS.md](AGENTS.md)
- Server MCP: [mcp_server/README.md](mcp_server/README.md)
- CLI standalone: [cli/mi9ctl.py](cli/mi9ctl.py) (`profile`, `doctor`, `push`, `rollback`)
- Trasferimento automatico Windows → MI9: [scripts/transfer_to_mi9.ps1](scripts/transfer_to_mi9.ps1)
- Diagnostica post-installazione: `bash scripts/mi9_doctor.sh`
- Audit Hardware MI9 su Ubuntu: `sudo bash scripts/check_mi9_hardware.sh`
