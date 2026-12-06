#!/usr/bin/env bash
# Script universale per deploy + auto-registrazione di un progetto nella dashboard MI9 Control.
# Uso sul server Ubuntu MI9:
#   MI9_AGENT_KEY="la-tua-chiave" bash scripts/mi9-deploy.sh /srv/projects/mio-progetto

set -euo pipefail

PROJECT_DIR="${1:-$(pwd)}"
MANIFEST="${PROJECT_DIR}/mi9.project.json"
DASHBOARD_URL="${MI9_DASHBOARD_URL:-http://127.0.0.1:8088}"
AGENT_KEY="${MI9_AGENT_KEY:-}"

if [ -z "$AGENT_KEY" ]; then
  echo "ERRORE: Imposta MI9_AGENT_KEY prima di eseguire mi9-deploy.sh" >&2
  exit 2
fi

if [ ! -f "$MANIFEST" ]; then
  echo "ERRORE: File mi9.project.json non trovato in $PROJECT_DIR"
  echo "Copia mi9.project.example.json in $MANIFEST prima di eseguire il deploy."
  exit 1
fi

cd "$PROJECT_DIR"

eval "$(python3 - "$MANIFEST" <<'PY'
import json, re, shlex, sys
with open(sys.argv[1], "r", encoding="utf-8") as fh:
    data = json.load(fh)
runtime = str(data.get("runtime", "docker")).strip()
slug = str(data.get("slug", "app")).strip().lower()
mem_mb = int((data.get("resource_limits") or {}).get("mem_mb") or 512)
cpus = float((data.get("resource_limits") or {}).get("cpus") or 0.75)
if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", slug):
    raise SystemExit(f"Slug non valido nel manifest: {slug}")
print(f"RUNTIME={shlex.quote(runtime)}")
print(f"SLUG={shlex.quote(slug)}")
print(f"MEM_MB={mem_mb}")
print(f"CPUS={cpus}")
PY
)"

CONTAINER_NAME="mi9-${SLUG}"
echo ">>> Deploy MI9 per '$SLUG' (runtime: $RUNTIME) in $PROJECT_DIR"

case "$RUNTIME" in
  docker)
    if [ -f "docker-compose.yml" ] || [ -f "compose.yml" ]; then
      docker compose up -d --build
    elif [ -f "Dockerfile" ]; then
      docker build -t "mi9/$SLUG:latest" .
      docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
      docker run -d \
        --name "$CONTAINER_NAME" \
        --restart unless-stopped \
        --cap-drop=ALL \
        --security-opt=no-new-privileges:true \
        --pids-limit=256 \
        --memory "${MEM_MB}m" \
        --cpus "${CPUS}" \
        --log-opt max-size=10m \
        --log-opt max-file=3 \
        --label mi9.managed=true \
        --label "mi9.slug=$SLUG" \
        "mi9/$SLUG:latest"
    else
      echo "Nessun docker-compose.yml o Dockerfile trovato in $PROJECT_DIR"
      exit 1
    fi
    ;;
  script)
    if [ -f "requirements.txt" ]; then
      python3 -m venv .venv
      .venv/bin/pip install --no-input -r requirements.txt
    fi
    echo "Ambiente Python pronto per script '$SLUG'."
    ;;
  systemd)
    echo "Runtime systemd: verifica che l'unità systemd sia attiva."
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
