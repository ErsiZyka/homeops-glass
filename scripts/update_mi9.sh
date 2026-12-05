#!/usr/bin/env bash
# Script di aggiornamento sicuro con snapshot SQLite pre-update e rollback automatico.
# Uso: bash scripts/update_mi9.sh

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

PORT="${DASHBOARD_PORT:-8088}"
if [ -f ".env" ]; then
  ENV_PORT="$(grep -E '^DASHBOARD_PORT=' .env | cut -d= -f2 || true)"
  [ -n "$ENV_PORT" ] && PORT="$ENV_PORT"
fi

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_FILE="$REPO_DIR/data/backups/pre_update_${STAMP}.db"
mkdir -p "$REPO_DIR/data/backups"

echo ">>> 1. Snapshot database pre-aggiornamento..."
if [ -f "$REPO_DIR/data/mi9_control.db" ]; then
  python3 - <<PY
import sqlite3
src = sqlite3.connect("$REPO_DIR/data/mi9_control.db")
dst = sqlite3.connect("$BACKUP_FILE")
src.backup(dst)
dst.close()
src.close()
print("  [OK] Snapshot salvato in $BACKUP_FILE")
PY
fi

echo ">>> 2. Tag immagine precedente per eventuale rollback..."
docker tag dashboard-server-mi9-dashboard:latest dashboard-server-mi9-dashboard:rollback 2>/dev/null || true

echo ">>> 3. Pull & Rebuild container..."
if [ -d ".git" ]; then
  git pull --ff-only || echo "  [WARN] git pull saltato (modifiche locali o nessun remote)"
fi
docker compose up -d --build

echo ">>> 4. Verifica healthcheck post-aggiornamento..."
for i in $(seq 1 20); do
  if curl -fsS "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
    echo "  [OK] Aggiornamento completato con successo!"
    exit 0
  fi
  sleep 2
done

echo "ERRORE: Healthcheck fallito! Avvio rollback automatico..."
if [ -f "$BACKUP_FILE" ]; then
  cp "$BACKUP_FILE" "$REPO_DIR/data/mi9_control.db"
fi
if docker image inspect dashboard-server-mi9-dashboard:rollback >/dev/null 2>&1; then
  docker tag dashboard-server-mi9-dashboard:rollback dashboard-server-mi9-dashboard:latest
  docker compose up -d --no-build
fi
exit 1
