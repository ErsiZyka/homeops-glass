#!/usr/bin/env bash
# Installer automatizzato, idempotente e non-distruttivo per MI9 Control su Ubuntu Server (22.04 / 24.04).
# Uso: bash scripts/install_ubuntu.sh [--configure-sudoers]

set -euo pipefail

CONFIGURE_SUDOERS="no"
for arg in "$@"; do
  case "$arg" in
    --configure-sudoers) CONFIGURE_SUDOERS="yes" ;;
  esac
done

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

echo "============================================================"
echo "  MI9 Control — Installazione Guidata su Ubuntu Server"
echo "============================================================"

preflight_checks() {
  local missing=()
  for bin in docker python3 curl ss ssh-keygen; do
    if ! command -v "$bin" >/dev/null 2>&1; then
      missing+=("$bin")
    fi
  done
  if ! docker compose version >/dev/null 2>&1; then
    missing+=("docker-compose-plugin")
  fi
  if [ "${#missing[@]}" -gt 0 ]; then
    echo "ERRORE: Prerequisiti mancanti: ${missing[*]}"
    echo "Esegui: sudo apt-get update && sudo apt-get install -y docker.io docker-compose-plugin python3 curl iproute2 openssh-client"
    exit 1
  fi
  if ! docker info >/dev/null 2>&1; then
    echo "ERRORE: Docker daemon non raggiungibile da $USER."
    echo "Verifica 'sudo systemctl enable --now docker' e aggiungi l'utente: sudo usermod -aG docker $USER && newgrp docker"
    exit 1
  fi

  local free_kb
  free_kb="$(df -Pk "$REPO_DIR" | awk 'NR==2 {print $4}')"
  if [ "${free_kb:-0}" -lt 5242880 ]; then
    echo "ERRORE: Spazio libero insufficiente (< 5 GB) in $REPO_DIR."
    exit 1
  fi

  local avail_mb
  avail_mb="$(awk '/MemAvailable/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 4096)"
  if [ "$avail_mb" -lt 1536 ]; then
    echo "  [WARN] Memoria disponibile bassa (${avail_mb} MB): scarica eventuali modelli Ollama pesanti prima della build."
  fi

  # Conflict check: verify mi9-dashboard doesn't belong to another directory
  if docker container inspect mi9-dashboard >/dev/null 2>&1; then
    local existing_dir
    existing_dir="$(docker inspect --format='{{index .Config.Labels "com.docker.compose.project.working_dir"}}' mi9-dashboard 2>/dev/null || true)"
    if [ -n "$existing_dir" ] && [ "$existing_dir" != "$REPO_DIR" ]; then
      echo "ERRORE: Esiste già un container 'mi9-dashboard' avviato da '$existing_dir'."
      exit 1
    fi
  fi
}

preflight_checks

# Rilevamento servizi esistenti (sola lettura)
echo ">>> Rilevamento servizi esistenti sul Mini PC..."
if docker ps --format '{{.Names}}' 2>/dev/null | grep -qE '^coolify$'; then
  echo "  [OK] Coolify rilevato: verrà integrato senza modificare i suoi container."
else
  echo "  [INFO] Container 'coolify' non rilevato al momento (potrai collegarlo da .env)."
fi

# Porta idempotente: riusa DASHBOARD_PORT se .env esiste già
pick_free_port() {
  local p=8088
  while [ "$p" -lt 8200 ]; do
    if [ "$p" -eq 8000 ] || [ "$p" -eq 11434 ]; then
      p=$((p + 1))
      continue
    fi
    if ! ss -tln 2>/dev/null | awk '{print $4}' | grep -qE ":${p}$"; then
      echo "$p"
      return
    fi
    p=$((p + 1))
  done
  echo "8088"
}

CHOSEN_PORT=""
if [ -f "$REPO_DIR/.env" ]; then
  CHOSEN_PORT="$(grep -E '^DASHBOARD_PORT=' "$REPO_DIR/.env" | head -n1 | cut -d= -f2- | tr -d '\r"'\'' ' || true)"
fi
if [ -z "$CHOSEN_PORT" ]; then
  CHOSEN_PORT="$(pick_free_port)"
fi
echo "  [OK] Porta dashboard configurata: ${CHOSEN_PORT}"

# Directory persistenti
mkdir -p "$REPO_DIR/data" "$REPO_DIR/data/backups" "$REPO_DIR/data/logs" "$REPO_DIR/ssh"
chmod 700 "$REPO_DIR/ssh"

PROJECTS_DIR="${PROJECTS_DIR:-/srv/projects}"
if [ ! -d "$PROJECTS_DIR" ]; then
  if [ -w "$(dirname "$PROJECTS_DIR")" ]; then
    mkdir -p "$PROJECTS_DIR"
  else
    sudo mkdir -p "$PROJECTS_DIR"
    sudo chown -R "$USER:$USER" "$PROJECTS_DIR"
  fi
fi
if [ ! -w "$PROJECTS_DIR" ]; then
  echo "  [WARN] $PROJECTS_DIR non scrivibile da $USER, correzione permessi..."
  sudo chown -R "$USER:$USER" "$PROJECTS_DIR"
fi

# Chiave SSH dedicata per Terminale Web con restrizione IP Docker/loopback
SSH_KEY_HOST="$REPO_DIR/ssh/mi9_ed25519"
if [ ! -f "$SSH_KEY_HOST" ]; then
  ssh-keygen -t ed25519 -N "" -C "mi9-control-terminal" -f "$SSH_KEY_HOST" >/dev/null
  chmod 600 "$SSH_KEY_HOST"
fi
mkdir -p "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
touch "$HOME/.ssh/authorized_keys"
chmod 600 "$HOME/.ssh/authorized_keys"
PUB_LINE="$(cat "${SSH_KEY_HOST}.pub")"
if ! grep -qF "$PUB_LINE" "$HOME/.ssh/authorized_keys"; then
  echo "from=\"127.0.0.1,::1,172.16.0.0/12\",no-port-forwarding,no-X11-forwarding,no-agent-forwarding ${PUB_LINE}" >> "$HOME/.ssh/authorized_keys"
  echo "  [OK] Chiave SSH Ed25519 autorizzata (ristretta a localhost/Docker bridge)."
fi

# Pin known_hosts per host.docker.internal
KH_FILE="$REPO_DIR/ssh/known_hosts"
if [ ! -s "$KH_FILE" ] && command -v ssh-keyscan >/dev/null 2>&1; then
  ssh-keyscan -T 3 -t ed25519 127.0.0.1 2>/dev/null | sed 's/^127\.0\.0\.1 /host.docker.internal /' > "$KH_FILE" || true
  [ -f "$KH_FILE" ] && chmod 644 "$KH_FILE"
fi

# Optional least-privilege sudoers for mi9-*.service & ollama.service
if [ "$CONFIGURE_SUDOERS" = "yes" ]; then
  SUDOERS_TMP="$(mktemp)"
  cat > "$SUDOERS_TMP" <<EOF
${USER} ALL=(root) NOPASSWD: /usr/bin/systemctl start mi9-*.service, /usr/bin/systemctl stop mi9-*.service, /usr/bin/systemctl restart mi9-*.service, /usr/bin/systemctl restart ollama.service
EOF
  if sudo visudo -cf "$SUDOERS_TMP" >/dev/null 2>&1; then
    sudo install -m 0440 "$SUDOERS_TMP" /etc/sudoers.d/mi9-control
    echo "  [OK] Policy sudoers least-privilege installata in /etc/sudoers.d/mi9-control"
  else
    echo "  [WARN] Validazione visudo fallita: policy sudoers non applicata."
  fi
  rm -f "$SUDOERS_TMP"
fi

# Generazione .env sicuro (umask 077, zero interpolazione heredoc, zero SIGPIPE)
LAN_IP="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
CORS_VAL="http://localhost:${CHOSEN_PORT},http://127.0.0.1:${CHOSEN_PORT}"
if [ -n "$LAN_IP" ]; then
  CORS_VAL="${CORS_VAL},http://${LAN_IP}:${CHOSEN_PORT}"
fi

if [ -f "$REPO_DIR/.env" ]; then
  echo "  [INFO] File .env già esistente: mantenuto invariato."
else
  eval "$(python3 - <<'PY'
import hashlib, secrets, string, shlex
alpha = string.ascii_letters + string.digits + "!@#_"
pw = "".join(secrets.choice(alpha) for _ in range(18))
secret_key = secrets.token_hex(32)
agent_key = "mi9_boot_" + secrets.token_hex(20)
salt = secrets.token_bytes(16)
digest = hashlib.scrypt(pw.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
pw_hash = f"scrypt${salt.hex()}${digest.hex()}"
print(f"ADMIN_PASS={shlex.quote(pw)}")
print(f"SECRET_KEY={shlex.quote(secret_key)}")
print(f"AGENT_KEY={shlex.quote(agent_key)}")
print(f"ADMIN_HASH={shlex.quote(pw_hash)}")
PY
)"
  (
    umask 077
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
SSH_KNOWN_HOSTS=/app/ssh/known_hosts
DATA_DIR=/app/data
SERVER_NAME=MI9-Ubuntu
CORS_ORIGINS=${CORS_VAL}
EOF
  )
  echo "============================================================"
  echo "  CREDENZIALI GENERATE (salvale ora in un password manager):"
  echo "  URL:         http://${LAN_IP:-127.0.0.1}:${CHOSEN_PORT}"
  echo "  Username:    admin"
  echo "  Password:    ${ADMIN_PASS}"
  echo "  Bootstrap X-MI9-Key: ${AGENT_KEY}"
  echo "============================================================"
fi

# Backup pre-upgrade + rollback in caso di re-run
PRE_IMG=""
PRE_BKP="$REPO_DIR/data/backups/pre_install_$(date -u +%Y%m%dT%H%M%SZ).db"
if [ -f "$REPO_DIR/data/mi9_control.db" ]; then
  python3 - "$REPO_DIR/data/mi9_control.db" "$PRE_BKP" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close()
src.close()
PY
fi
if docker container inspect mi9-dashboard >/dev/null 2>&1; then
  PRE_IMG="$(docker inspect --format='{{.Image}}' mi9-dashboard 2>/dev/null || true)"
  [ -n "$PRE_IMG" ] && docker tag "$PRE_IMG" mi9-control/dashboard:rollback 2>/dev/null || true
fi

echo ">>> Build immagine mi9-dashboard..."
docker compose build

echo ">>> Avvio container mi9-dashboard..."
docker compose up -d --no-build

echo ">>> Verifica stato /api/health su :${CHOSEN_PORT}..."
for i in $(seq 1 20); do
  if curl -fsS "http://127.0.0.1:${CHOSEN_PORT}/api/health" >/dev/null 2>&1; then
    echo "  [OK] MI9 Control operativo su http://127.0.0.1:${CHOSEN_PORT}"
    echo "  [INFO] Esegui 'bash scripts/mi9_doctor.sh' per la diagnostica completa."
    exit 0
  fi
  sleep 2
done

echo "ERRORE: /api/health non risponde entro 40s! Avvio rollback se disponibile..."
if [ -n "$PRE_IMG" ] && docker image inspect mi9-control/dashboard:rollback >/dev/null 2>&1; then
  docker compose stop mi9-dashboard || true
  if [ -f "$PRE_BKP" ]; then
    rm -f "$REPO_DIR/data/mi9_control.db-wal" "$REPO_DIR/data/mi9_control.db-shm"
    cp "$PRE_BKP" "$REPO_DIR/data/mi9_control.db"
  fi
  docker tag mi9-control/dashboard:rollback mi9-control/dashboard:latest
  docker compose up -d --no-build || true
fi
exit 1
