#!/usr/bin/env bash
# Comando diagnostico post-installazione per MI9 Control su Ubuntu Server.
# Uso: bash scripts/mi9_doctor.sh [--strict]

set -uo pipefail

STRICT="no"
for arg in "$@"; do
  [ "$arg" = "--strict" ] && STRICT="yes"
done

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

PASS=0
WARN=0
FAIL=0

report() {
  local level="$1"
  local name="$2"
  local msg="$3"
  printf "  [%-4s] %-24s %s\n" "$level" "$name" "$msg"
  case "$level" in
    PASS) PASS=$((PASS + 1)) ;;
    WARN) WARN=$((WARN + 1)) ;;
    FAIL) FAIL=$((FAIL + 1)) ;;
  esac
}

echo "============================================================"
echo "  MI9 Control — Post-Install Doctor Diagnostic"
echo "============================================================"

# 1. OS & Servizi Base
if grep -qi ubuntu /etc/os-release 2>/dev/null; then
  OS_NAME="$(. /etc/os-release && echo "$PRETTY_NAME")"
  report "PASS" "ubuntu_os" "$OS_NAME ($(uname -m))"
else
  report "WARN" "ubuntu_os" "OS rilevato: $(uname -s) $(uname -r)"
fi

if systemctl is-active docker >/dev/null 2>&1; then
  report "PASS" "systemd_docker" "docker.service attivo e running"
else
  report "FAIL" "systemd_docker" "docker.service non attivo"
fi

if systemctl is-active ssh >/dev/null 2>&1 || systemctl is-active sshd >/dev/null 2>&1 || systemctl is-active ssh.socket >/dev/null 2>&1; then
  report "PASS" "systemd_ssh" "SSH server attivo"
else
  report "WARN" "systemd_ssh" "SSH server non attivo (terminale host non raggiungibile)"
fi

# 2. Hardware MI9 (RAM, SSD, Temp, Radeon 760M)
AVAIL_MB="$(awk '/MemAvailable/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 0)"
TOTAL_MB="$(awk '/MemTotal/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 0)"
if [ "$AVAIL_MB" -ge 2048 ]; then
  report "PASS" "ram_headroom" "${AVAIL_MB} MB liberi su ${TOTAL_MB} MB"
elif [ "$AVAIL_MB" -ge 1024 ]; then
  report "WARN" "ram_headroom" "${AVAIL_MB} MB liberi su ${TOTAL_MB} MB"
else
  report "FAIL" "ram_headroom" "RAM critica: ${AVAIL_MB} MB liberi su ${TOTAL_MB} MB"
fi

SSD_PCT="$(df -P / | awk 'NR==2 {gsub("%",""); print $5}')"
SSD_FREE_GB="$(df -BG / | awk 'NR==2 {gsub("G",""); print $4}')"
if [ "${SSD_PCT:-0}" -lt 75 ]; then
  report "PASS" "ssd_root" "Uso / al ${SSD_PCT}% (${SSD_FREE_GB} GB liberi)"
elif [ "${SSD_PCT:-0}" -lt 85 ]; then
  report "WARN" "ssd_root" "Uso / elevato al ${SSD_PCT}% (${SSD_FREE_GB} GB liberi)"
else
  report "FAIL" "ssd_root" "SSD quasi pieno: ${SSD_PCT}% (${SSD_FREE_GB} GB liberi)"
fi

if [ -e /dev/dri/renderD128 ]; then
  report "PASS" "igpu_dri" "Device DRI/Radeon 760M rilevato"
else
  report "WARN" "igpu_dri" "Device /dev/dri/renderD128 assente"
fi

# 3. Sicurezza .env & SSH
PORT="8088"
if [ -f "$REPO_DIR/.env" ]; then
  PERM="$(stat -c '%a' "$REPO_DIR/.env" 2>/dev/null || echo 000)"
  if [ "$PERM" = "600" ] || [ "$PERM" = "400" ]; then
    report "PASS" "env_perms" ".env presente con permessi $PERM"
  else
    report "WARN" "env_perms" ".env ha permessi $PERM (raccomandato 600)"
  fi
  if grep -q $'\r' "$REPO_DIR/.env"; then
    report "FAIL" "env_crlf" ".env contiene caratteri CRLF Windows!"
  fi
  ENV_PORT="$(grep -E '^DASHBOARD_PORT=' "$REPO_DIR/.env" | head -n1 | cut -d= -f2- | tr -d '\r"'\'' ' || true)"
  [ -n "$ENV_PORT" ] && PORT="$ENV_PORT"
  if grep -qE '^(SECRET_KEY=change-this|AGENT_API_KEY=changeme-agent-key)' "$REPO_DIR/.env"; then
    report "FAIL" "default_secrets" "Credenziali di default ancora attive in .env!"
  else
    report "PASS" "default_secrets" "Segreti personalizzati configurati in .env"
  fi
else
  report "FAIL" "env_file" ".env mancante in $REPO_DIR"
fi

if [ -d "$REPO_DIR/ssh" ]; then
  SSH_PERM="$(stat -c '%a' "$REPO_DIR/ssh" 2>/dev/null || echo 000)"
  if [ "$SSH_PERM" = "700" ]; then
    report "PASS" "ssh_dir" "ssh/ permessi 700"
  else
    report "WARN" "ssh_dir" "ssh/ permessi $SSH_PERM (raccomandato 700)"
  fi
fi

# 4. Container & HTTP /api/health
if docker container inspect mi9-dashboard >/dev/null 2>&1; then
  RUNNING="$(docker inspect --format='{{.State.Running}}' mi9-dashboard 2>/dev/null || echo false)"
  HEALTH="$(docker inspect --format='{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' mi9-dashboard 2>/dev/null || echo none)"
  if [ "$RUNNING" = "true" ] && { [ "$HEALTH" = "healthy" ] || [ "$HEALTH" = "none" ]; }; then
    report "PASS" "container_state" "mi9-dashboard running (health=$HEALTH)"
  else
    report "FAIL" "container_state" "mi9-dashboard running=$RUNNING health=$HEALTH"
  fi

  if docker exec mi9-dashboard docker compose version >/dev/null 2>&1; then
    report "PASS" "container_compose" "docker + docker compose v2 operativi nel container"
  else
    report "FAIL" "container_compose" "docker compose non operativo dentro mi9-dashboard"
  fi
else
  report "WARN" "container_state" "Container mi9-dashboard non ancora avviato"
fi

if curl -fsS "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
  HEALTH_JSON="$(curl -fsS "http://127.0.0.1:${PORT}/api/health")"
  report "PASS" "http_health" "http://127.0.0.1:${PORT}/api/health -> $HEALTH_JSON"
else
  report "FAIL" "http_health" "http://127.0.0.1:${PORT}/api/health non risponde"
fi

# 5. SQLite Integrity
if [ -f "$REPO_DIR/data/mi9_control.db" ]; then
  SQL_RES="$(python3 - "$REPO_DIR/data/mi9_control.db" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
chk = c.execute("PRAGMA integrity_check;").fetchone()[0]
jm = c.execute("PRAGMA journal_mode;").fetchone()[0]
print(f"{chk}:{jm}")
PY
)"
  if [ "$SQL_RES" = "ok:wal" ]; then
    report "PASS" "sqlite_db" "integrity=ok, journal_mode=wal"
  else
    report "WARN" "sqlite_db" "stato SQLite: $SQL_RES"
  fi
else
  report "WARN" "sqlite_db" "mi9_control.db non ancora inizializzato"
fi

echo "------------------------------------------------------------"
echo "  Riepilogo: PASS=$PASS  WARN=$WARN  FAIL=$FAIL"
echo "============================================================"

if [ "$FAIL" -gt 0 ]; then
  exit 2
fi
if [ "$WARN" -gt 0 ] && [ "$STRICT" = "yes" ]; then
  exit 1
fi
exit 0
