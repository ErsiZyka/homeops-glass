# HomeOps Glass — Self-Hosted Control Panel & AI Agent Deploy Hub

Pannello di amministrazione centralizzato in stile **Apple Liquid Glass** per gestire **qualsiasi home server, Mini PC o VPS Linux/Ubuntu 24/7** da un'unica interfaccia sicura, con integrazione nativa per coding agent AI esterni via **MCP**, **CLI** e **API REST**.

> Puoi personalizzare il nome visualizzato del nodo in `.env` tramite `SERVER_NAME` (i prefissi interni di compatibilità CLI/MCP `mi9_*` e `mi9ctl` restano invariati per retrocompatibilità).

## A cosa serve

**HomeOps Glass** riunisce in un unico pannello leggero e protetto tutto ciò che normalmente richiede decine di tool separati (Coolify, terminali SSH multipli, monitor di sistema, file manager, gestione systemd, script/bot persistenti e backup):

1. **Controllo unificato dell'intero server**: telemetria live di CPU, RAM, dischi, GPU integrata e rete via WebSocket, container Docker, applicazioni/servizi/database Coolify, terminale SSH interattivo multi-tab, file manager confinato, unità `systemd`, modelli AI locali (Ollama), backup WAL-safe con SHA-256 e alert con notifiche Telegram.
2. **Interfaccia operativa per Coding Agent AI esterni (MCP + CLI + REST API)**: collegando agenti come Codex, OpenCode, PI Code Agent o DeepSeek tramite il server MCP dedicato (`mcp_server/mi9_mcp_server.py`) e token revocabili con permessi granulari, puoi chiedere semplicemente: *"Trasferisci questo progetto sul mio server, configuralo e avvialo"*. L'agente verifica risorse e porte libere, analizza dipendenze locali, carica l'archivio, cifra le variabili `.env`, esegue deploy versionati con healthcheck, rollback automatico e registra il servizio in dashboard.

---

## Funzionalità Principali
- **Telemetria Hardware Live & Diagnostica**: CPU per thread, RAM, storage, GPU integrata (`/sys/class/drm`), traffico di rete, uptime via WebSocket, rilevamento dinamico delle specifiche dell'host reale e pannello **Diagnostica Sistema Live** (`/api/agent/doctor`).
- **Terminale SSH Multi-Tab (`xterm.js` + `asyncssh`)**: sessioni interattive multiple verso host Linux/SSH con profili cifrati a riposo, `known_hosts` TOFU/strict e pulsante **Testa SSH** con 1 click.
- **File Manager Confinato**: navigazione, creazione inline (**Nuovo File**), upload, download, editor inline, creazione cartelle ed eliminazione protetta entro directory consentite (`ALLOWED_FILE_ROOTS`), con isolamento di `.env`, chiavi SSH e backup dagli agenti.
- **Processi & Servizi Systemd**: monitoraggio processi `psutil`, segnali protetti da conferma password Step-Up, controllo unità `systemd` e log `journalctl`.
- **Integrazione Coolify & Editor `.env` Progetti**: gestione applicazioni, servizi e database Coolify, deploy, log, variabili d'ambiente Coolify ed editor `.env` cifrato direttamente sulle card dei progetti gestiti.
- **Docker, Bot & Script Persistenti**: avvio/arresto/log container (isolati con label per gli agenti) ed esecuzione persistente o schedulata (`APScheduler`) di bot Telegram e app Python/Node/React con limiti memoria, rotazione log da 10 MB, auto-restart con backoff e riconciliazione al riavvio.
- **AI Locale (Ollama)**: monitor memoria disponibile, unload modelli dalla RAM e playground prompt.
- **Database, Backup CRUD, Snapshot & Alert**: creazione/eliminazione/esecuzione/ripristino backup PostgreSQL, SQLite e progetti con cron `APScheduler` e checksum SHA-256, snapshot piattaforma, alert automatici su risorse/crash e notifiche Telegram opzionali.
- **Sicurezza Multi-Livello**: hashing password `scrypt`, cookie `HttpOnly`, protezione CSRF/Origin, revoca JWT su logout, autorizzazione **Step-Up** monouso per operazioni distruttive, token agenti revocabili a scope granulari con ACL per slug e **Audit Log** persistente.

## Come funziona in pratica
1. **Avvii sul server Ubuntu**: lanci `install_ubuntu.sh` una sola volta; lo script rileva eventuali Docker/Coolify già attivi senza toccarli, genera segreti unici e avvia il pannello su una porta libera (es. `8088`).
2. **Gestisci tutto dal browser**: accedi con le credenziali generate, controlli CPU/RAM/SSD, apri terminali SSH multipli, modifichi file, controlli container Docker, app Coolify, bot/script e pianifichi backup.
3. **Colleghi i tuoi Coding Agent AI**: generi un **Token Agente** in *Sicurezza & Agenti* con i soli permessi necessari e incolli la config MCP pronta. Quando chiedi all'agente *"Trasferisci questo progetto sul mio server e avvialo"*, l'agente ispeziona risorse e porte libere, carica i file, cifra `.env`, avvia il servizio con healthcheck/rollback automatico e lo rende subito visibile nella dashboard.

---

## 1. Trasferimento da Windows e Installazione su Ubuntu Server

Se stai sviluppando su Windows e vuoi trasferire la piattaforma sul tuo server Ubuntu:
```powershell
.\scripts\transfer_to_mi9.ps1 -TargetHost <IP_DEL_SERVER> -User ubuntu -RunInstall
```

Oppure direttamente sul server Ubuntu / VPS:
```bash
git clone https://github.com/ErsiZyka/homeops-glass.git /opt/homeops-glass
cd /opt/homeops-glass
sudo bash scripts/install_ubuntu.sh
bash scripts/mi9_doctor.sh --strict
```
Lo script di installazione:
1. Verifica prerequisiti (`docker`, `docker compose`, `python3`, `curl`, `openssl`, `ss`).
2. Rileva eventuali container **Coolify** e **Docker** esistenti senza comprometterli.
3. Seleziona una porta libera (default `8088`, evitando conflitti con Coolify su `8000`).
4. Genera password casuale (`scrypt`), `SECRET_KEY`, `AGENT_API_KEY` e una chiave SSH Ed25519 dedicata (`ssh/` `0700`, `.env` `0600`).
5. Avvia il container dashboard con persistenza in `./data` e `/srv/projects`.

### Aggiornamento e Rollback Piattaforma
```bash
bash scripts/update_mi9.sh
```
Crea uno snapshot SQLite WAL-safe pre-update, ricostruisce l'immagine ed esegue rollback automatico se `/api/health` fallisce.

---

## 2. Sviluppo / Anteprima Locale su Windows

Su Windows `DEMO_MODE=auto` attiva la modalità Preview senza richiedere Docker locale:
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
   > *"Trasferisci questo progetto sul mio server, configuralo e avvialo."*

---

## 4. Documentazione & Script Utili
- Architettura tecnica: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Guida operativa Agenti AI: [AGENTS.md](AGENTS.md)
- Server MCP: [mcp_server/README.md](mcp_server/README.md)
- CLI standalone: [cli/mi9ctl.py](cli/mi9ctl.py) (`profile`, `doctor`, `push`, `rollback`)
- Trasferimento automatico Windows → Ubuntu: [scripts/transfer_to_mi9.ps1](scripts/transfer_to_mi9.ps1)
- Diagnostica post-installazione: `bash scripts/mi9_doctor.sh`
- Audit hardware su Linux: `sudo bash scripts/check_mi9_hardware.sh`
