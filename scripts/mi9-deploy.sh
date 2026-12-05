#!/usr/bin/env bash
# Script universale per deploy + auto-registrazione di un progetto nella dashboard MI9 Control.
# Uso sul server Ubuntu MI9:
#   MI9_AGENT_KEY="la-tua-chiave" bash scripts/mi9-deploy.sh /srv/projects/mio-progetto

set -euo pipefail

PROJECT_DIR="${1:-$(pwd)}"
MANIFEST="${PROJECT_DIR}/mi9.project.json"
DASHBOARD_URL="${MI9_DASHBOARD_URL:-http://127.0.0.1:8000}"
AGENT_KEY="${MI9_AGENT_KEY:-changeme-agent-key}"

if [ ! -f "$MANIFEST" ]; then
  echo "ERRORE: File mi9.project.json non trovato in $PROJECT_DIR"
  echo "Copia mi9.project.example.json in $MANIFEST prima di eseguire il deploy."
  exit 1
fi

cd "$PROJECT_DIR"

RUNTIME="$(python3 -c "import json; print(json.load(open('$MANIFEST')).get('runtime','docker'))")"
SLUG="$(python3 -c "import json; print(json.load(open('$MANIFEST')).get('slug','app'))")"

echo ">>> Deploy MI9 per '$SLUG' (runtime: $RUNTIME) in $PROJECT_DIR"

case "$RUNTIME" in
  docker)
    if [ -f "docker-compose.yml" ] || [ -f "compose.yml" ]; then
      docker compose up -d --build
    elif [ -f "Dockerfile" ]; then
      docker build -t "mi9/$SLUG:latest" .
      docker rm -f "$SLUG" >/dev/null 2>&1 || true
      docker run -d --name "$SLUG" --restart unless-stopped "mi9/$SLUG:latest"
    else
      echo "Nessun docker-compose.yml o Dockerfile trovato in $PROJECT_DIR"
      exit 1
    fi
    ;;
  script)
    if [ -f "requirements.txt" ]; then
      python3 -m venv .venv
      .venv/bin/pip install -r requirements.txt
    fi
    echo "Ambiente Python pronto per script '$SLUG'."
    ;;
  systemd)
    echo "Runtime systemd: assicurati che il servizio unit sia attivo (systemctl restart ...)."
    ;;
  coolify)
    echo "Runtime Coolify: il deploy viene gestito da Coolify control plane."
    ;;
  *)
    echo "Runtime non riconosciuto: $RUNTIME"
    exit 1
    ;;
esac

echo ">>> Registrazione automatica su MI9 Control ($DASHBOARD_URL/api/agent/register)..."
curl -fsS -X POST "${DASHBOARD_URL}/api/agent/register" \
  -H "Content-Type: application/json" \
  -H "X-MI9-Key: ${AGENT_KEY}" \
  -d @"${MANIFEST}"

echo
echo ">>> Completato! Il progetto '$SLUG' ora è visibile in MI9 Control."
