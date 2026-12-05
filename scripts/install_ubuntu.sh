#!/usr/bin/env bash
# Installer automatizzato e idempotente per MI9 Control su Ubuntu Server (22.04 / 24.04).
# Non altera container Docker o installazioni Coolify già presenti sul server.
# Uso: bash scripts/install_ubuntu.sh

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

echo "============================================================"
echo "  MI9 Control — Installazione Guidata su Ubuntu Server"
echo "============================================================"

# 1. Verifica prerequisiti
MISSING=()
for bin in docker python3 curl openssl ss; do
  if ! command -v "$bin" >/dev/null 2>&1; then
    MISSING+=("$bin")
  fi
done
if ! docker compose version >/dev/null 2>&1; then
  MISSING+=("docker-compose-plugin")
fi
if [ "${#MISSING[@]}" -gt 0 ]; then
  echo "ERRORE: Prerequisiti mancanti: ${MISSING[*]}"
  echo "Installa i pacchetti richiesti su Ubuntu prima di continuare."
  exit 1
fi

# 2. Rilevamento Docker & Coolify esistenti (sola lettura)
echo ">>> Rilevamento servizi esistenti sul Mini PC..."
COOLIFY_DETECTED="no"
if docker ps --format '{{.Names}}' 2>/dev/null | grep -qE '^coolify$'; then
  COOLIFY_DETECTED="yes"
  echo "  [OK] Coolify rilevato: verrà integrato senza modificare i suoi container."
else
  echo "  [INFO] Container 'coolify' non rilevato al momento (potrai collegarlo in seguito da .env)."
fi

# 3. Ricerca porta libera (evita 8000 di Coolify e porte occupate)
pick_free_port() {
  local p=8088
  while ss -tln 2>/dev/null | awk '{print $4}' | grep -qE ":${p}$"; do
    p=$((p + 1))
  done
  echo "$p"
}
CHOSEN_PORT="$(pick_free_port)"
echo "  [OK] Porta assegnata alla dashboard MI9 Control: ${CHOSEN_PORT}"

# 4. Directory persistenti
mkdir -p "$REPO_DIR/data" "$REPO_DIR/data/backups" "$REPO_DIR/data/logs" "$REPO_DIR/ssh"
PROJECTS_DIR="${PROJECTS_DIR:-/srv/projects}"
if [ ! -d "$PROJECTS_DIR" ]; then
  if [ -w "$(dirname "$PROJECTS_DIR")" ]; then
    mkdir -p "$PROJECTS_DIR"
  else
    sudo mkdir -p "$PROJECTS_DIR"
    sudo chown -R "$USER:$USER" "$PROJECTS_DIR"
  fi
fi

# 5. Chiave SSH dedicata per Terminale Web verso l'host Ubuntu
SSH_KEY_HOST="$REPO_DIR/ssh/mi9_ed25519"
if [ ! -f "$SSH_KEY_HOST" ]; then
  ssh-keygen -t ed25519 -N "" -C "mi9-control-terminal" -f "$SSH_KEY_HOST" >/dev/null
  chmod 600 "$SSH_KEY_HOST"
  mkdir -p "$HOME/.ssh"
  chmod 700 "$HOME/.ssh"
  touch "$HOME/.ssh/authorized_keys"
  chmod 600 "$HOME/.ssh/authorized_keys"
  if ! grep -qF "$(cat "${SSH_KEY_HOST}.pub")" "$HOME/.ssh/authorized_keys"; then
    cat "${SSH_KEY_HOST}.pub" >> "$HOME/.ssh/authorized_keys"
  fi
  echo "  [OK] Chiave SSH Ed25519 dedicata generata e autorizzata per l'utente ${USER}."
fi

# 6. Generazione .env sicuro (senza sovrascrivere se già presente)
if [ -f "$REPO_DIR/.env" ]; then
  echo "  [INFO] File .env già esistente: mantenuto invariato."
else
  ADMIN_PASS="$(openssl rand -base64 18 | tr -dc 'A-Za-z0-9!@#_' | head -c 18)"
  SECRET_KEY="$(openssl rand -hex 32)"
  AGENT_KEY="mi9_boot_$(openssl rand -hex 20)"
  ADMIN_HASH="$(python3 - <<PY
import hashlib, secrets
salt = secrets.token_bytes(16)
digest = hashlib.scrypt(b"${ADMIN_PASS}", salt=salt, n=2**14, r=8, p=1, dklen=32)
print(f"scrypt\${salt.hex()}\${digest.hex()}")
PY
)"
  cat > "$REPO_DIR/.env" <<EOF
ADMIN_USERNAME=admin
ADMIN_PASSWORD=unused-hash-active
ADMIN_PASSWORD_HASH=${ADMIN_HASH}
SECRET_KEY=${SECRET_KEY}
DEMO_MODE=false
DASHBOARD_PORT=${CHOSEN_PORT}
OLLAMA_URL=http://host.docker.internal:11434
COOLIFY_URL=http://host.docker.internal:8000
COOLIFY_API_TOKEN=
AGENT_API_KEY=${AGENT_KEY}
PROJECTS_DIR=${PROJECTS_DIR}
TERMINAL_ENABLED=true
SSH_HOST=host.docker.internal
SSH_PORT=22
SSH_USER=${USER}
SSH_KEY_PATH=/app/ssh/mi9_ed25519
DATA_DIR=/app/data
SERVER_NAME=MI9-Ubuntu
CORS_ORIGINS=http://localhost:${CHOSEN_PORT},http://127.0.0.1:${CHOSEN_PORT}
EOF
  chmod 600 "$REPO_DIR/.env"
  echo "============================================================"
  echo "  CREDENZIALI GENERATE (salvale ora in un password manager):"
  echo "  URL:         http://$(hostname -I | awk '{print $1}'):${CHOSEN_PORT}"
  echo "  Username:    admin"
  echo "  Password:    ${ADMIN_PASS}"
  echo "  Bootstrap X-MI9-Key: ${AGENT_KEY}"
  echo "============================================================"
fi

# 7. Build e avvio container
echo ">>> Build e avvio di mi9-dashboard..."
docker compose up -d --build

# 8. Verifica healthcheck
echo ">>> Verifica stato /api/health..."
for i in $(seq 1 20); do
  if curl -fsS "http://127.0.0.1:${CHOSEN_PORT}/api/health" >/dev/null 2>&1; then
    echo "  [OK] MI9 Control operativo su http://127.0.0.1:${CHOSEN_PORT}"
    exit 0
  fi
  sleep 2
done

echo "ERRORE: /api/health non ha risposto entro 40 secondi. Controlla 'docker logs mi9-dashboard'."
exit 1
