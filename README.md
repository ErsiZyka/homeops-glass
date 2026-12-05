# MI9 Control — Dashboard Server Unificata (Apple Liquid Glass)

Pannello di controllo personale progettato per il tuo Mini PC **MI9** (**AMD Ryzen 5 7640HS**, **6C/12T Zen 4**, **16 GB RAM**, **256 GB SSD**, **AMD Radeon 760M RDNA 3**, **Ubuntu Server 24/7**).

Combina in un'unica interfaccia stile **Apple Liquid Glass**:
- **Telemetria Hardware Live**: CPU (12 thread + matrice 6C×2T), RAM 16 GB, SSD 256 GB con soglia alert, iGPU Radeon 760M (`/sys/class/drm`), traffico di rete.
- **Coolify & Progetti**: gestione diretta di applicazioni/servizi Coolify via REST API v1 (`Deploy`, `Start`, `Stop`, `Restart`) + registro progetti deployati dagli Agenti AI.
- **Docker**: lista container, stato, RAM, Start/Stop/Restart e **Log Drawer** in tempo reale.
- **Bot Telegram, Script Python & Automazioni**: avvio/stop/esecuzione manuale e log.
- **Terminale Web Integrato (`xterm.js`)**: shell PTY reale su Ubuntu Server (o preview interattiva su Windows) accessibile dal browser.
- **AI Locale (Ollama)**: budget memoria unificata 16 GB (OS + Container + LLM), scaricamento modelli dalla RAM e playground prompt.
- **Database, Backup & Quick Links**: stato PostgreSQL/Redis/SQLite, job di backup, ripartizione SSD 256 GB e scorciatoie.
- **Hardware MI9 & Checklist**: specifiche complete + checklist interattiva per le voci *Ancora da verificare* con script automatico `scripts/check_mi9_hardware.sh`.

---

## 1. Avvio Rapido in Locale (Windows / Sviluppo)

Su Windows la dashboard attiva automaticamente la modalità **Preview/Demo** (`DEMO_MODE=auto`) così puoi testare tutte le schermate, il terminale, Coolify e i bot senza bisogno di Docker locale.

### Backend (terminale 1)
```powershell
copy .env.example .env
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

### Frontend (terminale 2, opzionale in dev con Hot Reload)
```powershell
cd frontend
npm run dev
```
Apri `http://localhost:5173` (oppure `http://127.0.0.1:8000` dopo `npm run build`).
Credenziali iniziali in `.env`: `admin` / `changeme-mi9`.

---

## 2. Deploy su Ubuntu Server (Docker Compose o Coolify)

1. Copia `.env.example` in `.env` e **cambia subito** `ADMIN_PASSWORD`, `SECRET_KEY` e `AGENT_API_KEY`:
   ```bash
   cp .env.example .env
   nano .env
   ```
2. Crea la cartella standard progetti sul Mini PC:
   ```bash
   sudo mkdir -p /srv/projects && sudo chown -R $USER:$USER /srv/projects
   ```
3. Avvia il container unificato (FastAPI + React build):
   ```bash
   docker compose up -d --build
   ```
4. **Su Coolify**: puoi importare questo repository come risorsa Docker Compose / Dockerfile, impostare le variabili d'ambiente dal `.env.example`, montare `/var/run/docker.sock`, `/sys:/sys:ro`, `/srv/projects:/srv/projects` e la cartella persistente `/app/data`.

### Collegare Coolify dentro la Dashboard
In Coolify vai su **Keys & Tokens -> API tokens**, crea un token e inseriscilo in `.env`:
```env
COOLIFY_URL=http://host.docker.internal:8000
COOLIFY_API_TOKEN=il-tuo-token-coolify
```

---

## 3. Come far deployare nuovi progetti al tuo Agente AI

Leggi [AGENT_DEPLOY_GUIDE.md](file:///c:/Users/ersi/Desktop/dashboard%20server/AGENT_DEPLOY_GUIDE.md) oppure apri il pulsante **Kit Auto-Deploy Agente AI** dentro la sezione **Coolify & Progetti** della dashboard.

In sintesi:
1. Ogni progetto viene salvato in `/srv/projects/<slug>` con un file `mi9.project.json` (vedi [mi9.project.example.json](file:///c:/Users/ersi/Desktop/dashboard%20server/mi9.project.example.json)).
2. Lo script [scripts/mi9-deploy.sh](file:///c:/Users/ersi/Desktop/dashboard%20server/scripts/mi9-deploy.sh) avvia il progetto e chiama `POST /api/agent/register` con header `X-MI9-Key`.
3. Il progetto appare immediatamente in **Coolify & Progetti**, nei **Quick Links** (se ha un URL) e in **Bot & Script** (se è un bot o script Python).

---

## 4. Audit Hardware MI9 su Ubuntu Server

Per verificare automaticamente tipologia/frequenza RAM, porte Ethernet, Wi-Fi e slot M.2 liberi:
```bash
sudo bash scripts/check_mi9_hardware.sh
```
Poi riporta i valori nella sezione **Hardware MI9** della dashboard.
