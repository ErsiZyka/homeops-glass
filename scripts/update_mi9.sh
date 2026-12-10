#!/usr/bin/env bash
# Script di aggiornamento sicuro con snapshot SQLite WAL-safe, pre-build zero-downtime e rollback verificato.
# Uso: bash scripts/update_mi9.sh

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

PORT="${DASHBOARD_PORT:-8088}"
if [ -f ".env" ]; then
  ENV_PORT="$(grep -E '^DASHBOARD_PORT=' .env | head -n1 | cut -d= -f2- | tr -d '\r"'\'' ' || true)"
  [ -n "$ENV_PORT" ] && PORT="$ENV_PORT"
fi

# Preflight spazio libero >= 3 GB
FREE_KB="$(df -Pk "$REPO_DIR" | awk 'NR==2 {print $4}')"
if [ "${FREE_KB:-0}" -lt 3145728 ]; then
  echo "ERRORE: Spazio SSD insufficiente (< 3 GB) per eseguire aggiornamento e snapshot."
  exit 1
fi

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_FILE="$REPO_DIR/data/backups/pre_update_${STAMP}.db"
mkdir -p "$REPO_DIR/data/backups"

echo ">>> 1. Snapshot database SQLite pre-aggiornamento..."
if [ -f "$REPO_DIR/data/mi9_control.db" ]; then
  python3 - "$REPO_DIR/data/mi9_control.db" "$BACKUP_FILE" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close()
src.close()
print(f"  [OK] Snapshot salvato in {sys.argv[2]}")
PY
fi

# Mantieni solo gli ultimi 10 snapshot pre_update_* (tollerando cartella vuota sotto set -euo pipefail)
mapfile -t PRE_SNAPS < <(find "$REPO_DIR/data/backups" -maxdepth 1 -type f -name 'pre_update_*.db' -printf '%T@ %p\n' 2>/dev/null | sort -rn | awk '{print $2}')
if [ "${#PRE_SNAPS[@]}" -gt 10 ]; then
  rm -f -- "${PRE_SNAPS[@]:10}"
fi

echo ">>> 2. Salvataggio immagine e commit correnti per eventuale rollback..."
PREV_COMMIT="$(git rev-parse HEAD 2>/dev/null || true)"
PREV_IMG="$(docker inspect --format='{{.Image}}' mi9-dashboard 2>/dev/null || true)"
if [ -n "$PREV_IMG" ]; then
  docker tag "$PREV_IMG" mi9-control/dashboard:rollback 2>/dev/null || true
fi

echo ">>> 3. Git Pull & Pre-Build (container corrente resta attivo durante la build)..."
if [ -d ".git" ]; then
  git pull --ff-only || echo "  [WARN] git pull saltato (modifiche locali o nessun remote)"
fi

if ! docker compose build; then
  echo "ERRORE: docker compose build fallito. Container esistente non toccato."
  exit 1
fi

echo ">>> 4. Avvio nuova release e verifica /api/health su :${PORT}..."
ROLLBACK=0
if ! docker compose up -d --no-build; then
  ROLLBACK=1
fi

if [ "$ROLLBACK" -eq 0 ]; then
  for i in $(seq 1 20); do
    if curl -fsS "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
      echo "  [OK] Aggiornamento completato e verificato con successo!"
      exit 0
    fi
    sleep 2
  done
  ROLLBACK=1
fi

echo "ERRORE: Deploy fallito! Avvio rollback WAL-safe..."
docker compose stop mi9-dashboard || true
if [ -f "$BACKUP_FILE" ]; then
  rm -f "$REPO_DIR/data/mi9_control.db-wal" "$REPO_DIR/data/mi9_control.db-shm"
  cp "$BACKUP_FILE" "$REPO_DIR/data/mi9_control.db.tmp"
  mv "$REPO_DIR/data/mi9_control.db.tmp" "$REPO_DIR/data/mi9_control.db"
fi
if docker image inspect mi9-control/dashboard:rollback >/dev/null 2>&1; then
  docker tag mi9-control/dashboard:rollback mi9-control/dashboard:latest
  docker compose up -d --no-build
  for i in $(seq 1 15); do
    if curl -fsS "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
      echo "  [OK] Rollback completato e verificato su :${PORT}."
      exit 1
    fi
    sleep 2
  done
fi
echo "CRITICO: Rollback non riuscito, controlla 'docker logs mi9-dashboard'."
exit 2
