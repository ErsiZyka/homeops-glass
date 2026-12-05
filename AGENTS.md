# AGENTS.md — Istruzioni Operative per Coding Agent sul Server MI9

Questo repository fornisce l'interfaccia operativa (**API REST + Server MCP `mi9-control` + CLI `mi9ctl`**) che consente a qualsiasi agente AI (Codex, OpenCode, PI Code Agent, DeepSeek Harness, ecc.) di eseguire autonomamente il comando dell'utente:

> *"Trasferisci questo progetto sul mio server MI9, configuralo e avvialo."*

---

## 1. Profilo del Server Target (MI9)
- **CPU**: AMD Ryzen 5 7640HS (6 core / 12 thread Zen 4, 4.3–5.0 GHz)
- **GPU**: AMD Radeon 760M (RDNA 3, 8 CU)
- **RAM**: **16 GB condivisi** con la iGPU (non saturare con build pesanti o LLM >7B simultanei)
- **Storage**: **256 GB SSD NVMe** (mantieni sempre >20% spazio libero, pulisci cache non necessarie)
- **OS**: Ubuntu Server 24/7
- **Directory progetti**: `/srv/projects/<slug>` (`releases/<version>` + `current/`)

---

## 2. Flusso Autonomo in 12 Passi per l'Agente

Quando l'utente chiede di deployare un progetto sul server MI9, segui rigorosamente quest'ordine usando i tool MCP `mi9_*` (oppure la CLI `cli/mi9ctl.py` / API `/api/agent/*` con header `X-MI9-Key`):

1. **Ispeziona stato e risorse MI9**: chiama `mi9_get_server_profile()` (`GET /api/agent/server-profile`). Verifica RAM libera, SSD libero, porte TCP già occupate (`occupied_ports`), container Docker e app Coolify esistenti.
2. **Analizza il progetto locale**: chiama `mi9_analyze_local_project(local_path)` per identificare `Dockerfile`, `docker-compose.yml`, `requirements.txt`, `pyproject.toml`, `package.json`, bot Telegram o API.
3. **Scegli il runtime ottimale**:
   - `coolify`: per siti web/API esposti con dominio e certificato SSL tramite Coolify (`mi9_list_coolify` / `mi9_coolify_action`).
   - `docker`: per servizi con `Dockerfile` o `docker-compose.yml` che richiedono limiti di memoria e isolamento.
   - `script`: per bot Telegram o script Python leggeri gestiti in background persistente con `auto_restart` e file log dedicato.
4. **Scegli porte libere e limiti RAM**: evita tutte le porte in `occupied_ports` (e la porta `8088` della dashboard / `8000` di Coolify). Imposta sempre un limite memoria (`mem_mb`, es. `256` per bot Telegram, `512` per API).
5. **Trasferisci il bundle**: chiama `mi9_upload_project(slug, local_path, version)` (`POST /api/agent/projects/{slug}/upload`). L'archivio esclude automaticamente `.git`, `node_modules`, `.venv`, `__pycache__`.
6. **Configura le variabili d'ambiente e i segreti**: chiama `mi9_set_project_env(slug, env_json)` (`PUT /api/agent/projects/{slug}/env`). I segreti vengono cifrati in SQLite (`Fernet`) e scritti su `.env` con permessi `0600`. Non stampare mai i segreti in chiaro nei log.
7. **Database**: prima di creare nuovi database, controlla via `mi9_list_coolify()` o `mi9_list_docker()` se `postgres-main` o `redis-cache` sono già attivi sul server per riutilizzarli senza duplicare RAM.
8. **Avvia e verifica healthcheck**: chiama `mi9_deploy_project(...)` (`POST /api/agent/projects/{slug}/deploy`) passando `health_url` (es. `http://127.0.0.1:<porta>/health`) quando disponibile.
9. **Rollback automatico**: se il deploy o l'healthcheck falliscono e esiste una versione precedente, il backend esegue automaticamente il rollback alla release precedente; puoi anche invocarlo esplicitamente con `mi9_rollback_project(slug, version)`.
10. **Verifica log e stato finale**: controlla `mi9_get_project_status(slug)` e `mi9_get_project_logs(slug)` prima di confermare all'utente.
11. **Alert**: controlla `mi9_list_alerts()` per assicurarti che non siano comparsi alert su risorse o crash.
12. **Regole di sicurezza**:
    - Usa sempre un token revocabile generato dalla pagina **Sicurezza & Agenti** con i soli scope necessari (`server:read`, `files:write`, `env:write`, `projects:deploy`, `projects:rollback`, `logs:read`).
    - Ogni tua chiamata è registrata nell'**Audit Log**.
    - Non modificare mai container di sistema (`coolify`, `coolify-proxy`, `mi9-dashboard`) senza richiesta esplicita dell'utente.
