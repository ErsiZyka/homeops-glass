# AGENT_DEPLOY_GUIDE — Playbook di Deploy Automatico su Server MI9

Questo documento istruisce qualsiasi **Agente AI** quando l'utente chiede:
> *"Trasferisci questo progetto sul mio server MI9 e rendilo visibile dalla dashboard."*

---

## 1. Specifiche & Convenzioni del Server MI9
- **Hardware**: Mini PC MI9 · AMD Ryzen 5 7640HS (6C/12T) · 16 GB RAM condivisa · 256 GB SSD · Ubuntu Server 24/7
- **Cartella standard progetti**: `/srv/projects/<slug>`
- **Pannello gestione unificato**: `MI9 Control` (porta default `8000`)
- **Piattaforme attive**: Docker, Coolify, Python 3, Ollama locale (`:11434`), PostgreSQL/Redis.

---

## 2. Procedura Standard per l'Agente

### Passo A — Prepara il manifest `mi9.project.json` nel progetto
Crea (o aggiorna) il file `mi9.project.json` nella root del progetto da trasferire:

```json
{
  "name": "Nome Leggibile Progetto",
  "slug": "nome-progetto",
  "type": "web | api | telegram_bot | python_script | automation | docker_service",
  "runtime": "coolify | docker | systemd | script",
  "path": "/srv/projects/nome-progetto",
  "url": "https://nome-progetto.tuodominio.it",
  "docker_container": "nome-container-docker",
  "coolify_uuid": "",
  "schedule": "Sempre attivo (24/7)",
  "deployed_by": "agent",
  "description": "Cosa fa il progetto"
}
```

> **Nota sui `type` speciali:**
> - Se `type` è `telegram_bot`, `python_script` o `automation`, MI9 Control lo aggiunge **automaticamente** anche nella sezione **Bot & Script** così potrai avviarlo/fermarlo e leggerne i log!
> - Se `url` è compilato, MI9 Control lo aggiunge **automaticamente** nei **Quick Links**.

### Passo B — Trasferisci i file sul server MI9
Esempio con `rsync` o `scp` verso `/srv/projects/<slug>`:
```bash
ssh utente@mi9-server "mkdir -p /srv/projects/<slug>"
rsync -avz --exclude node_modules --exclude .venv --exclude .git ./ utente@mi9-server:/srv/projects/<slug>/
```

### Passo C — Avvia e registra automaticamente in MI9 Control
Sul server MI9 esegui:
```bash
cd /srv/projects/<slug>
MI9_AGENT_KEY="<AGENT_API_KEY_DEL_DOT_ENV>" bash /srv/projects/dashboard-server/scripts/mi9-deploy.sh .
```

Oppure chiama direttamente l'API REST dopo il deploy (anche da Coolify webhook / CI):
```bash
curl -X POST http://127.0.0.1:8000/api/agent/register \
  -H "Content-Type: application/json" \
  -H "X-MI9-Key: <AGENT_API_KEY>" \
  -d @mi9.project.json
```

---

## 3. Regole per la RAM 16 GB del MI9
- Non avviare build pesanti in parallelo con modelli LLM 7B caricati in RAM.
- Per bot Telegram e micro-API FastAPI usa immagini Alpine/Slim (`python:3.12-slim`, `node:22-alpine`) e imposta sempre `restart: unless-stopped`.
