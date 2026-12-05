# MI9 MCP Server

Server MCP ufficiale per collegare coding agent esterni (Codex, OpenCode, PI Code Agent, DeepSeek Harness, ecc.) al tuo Mini PC **MI9**.

## Requisiti
Usa il Python virtualenv del progetto (`backend/.venv`) o qualsiasi Python >= 3.11 con `mcp==2.3.0` e `httpx`:
```bash
export MI9_URL="http://IP-DEL-TUO-MI9:8088"
export MI9_API_KEY="mi9_tok_..."
python mcp_server/mi9_mcp_server.py
```

## Tool esposti
- `mi9_get_server_profile` — hardware, RAM/SSD liberi, porte occupate, Docker, Coolify, Ollama
- `mi9_analyze_local_project` — analisi locale dipendenze prima del deploy
- `mi9_upload_project` — upload compresso con esclusioni automatiche
- `mi9_set_project_env` — salvataggio cifrato `.env`
- `mi9_deploy_project` — deploy versionato + healthcheck + registrazione automatica
- `mi9_rollback_project` — rollback a release precedente
- `mi9_list_projects`, `mi9_get_project_status`, `mi9_get_project_logs`
- `mi9_list_coolify`, `mi9_coolify_action`, `mi9_list_docker`, `mi9_list_alerts`
