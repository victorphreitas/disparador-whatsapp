#!/usr/bin/env bash
# Sobe API (8001) e Vite (5174) num banco descartável, sem worker: nada é enviado.
# Cada etapa de escrita só roda depois de scripts/e2e_db.py confirmar a conexão efetiva.
# Uso: make e2e-up | make e2e-down
set -euo pipefail
umask 077

cd "$(dirname "$0")/.."
PY=.venv/bin/python
API_URL=http://localhost:8001

stop_processes() {
  for pid_file in .e2e/api.pid .e2e/vite.pid; do
    if [[ -f "$pid_file" ]]; then
      kill "$(cat "$pid_file")" 2>/dev/null || true
    fi
  done
}

teardown() {
  stop_processes
  if [[ -f .e2e/env ]]; then
    # shellcheck disable=SC1091
    source .e2e/env
    "$PY" -m scripts.e2e_db drop || echo "Banco descartável mantido: confira a mensagem acima." >&2
  fi
  rm -f .e2e/env .e2e/api.pid .e2e/vite.pid .e2e/api.log .e2e/vite.log
  if [[ -d .e2e ]]; then
    rmdir .e2e
  fi
}

up() {
  if [[ -e .e2e ]]; then
    echo "INTERROMPIDO: ambiente já existe. Rode make e2e-down." >&2
    exit 2
  fi
  mkdir .e2e
  trap 'echo "Falhou: desfazendo." >&2; teardown' ERR

  "$PY" -m scripts.e2e_db env > .e2e/env
  # shellcheck disable=SC1091
  source .e2e/env
  "$PY" -m scripts.e2e_db create
  "$PY" -m scripts.e2e_db check
  "$PY" -m alembic upgrade head
  "$PY" -m scripts.e2e_db check
  "$PY" -m scripts.create_admin

  nohup "$PY" -m uvicorn app.main:app --port 8001 > .e2e/api.log 2>&1 &
  echo $! > .e2e/api.pid
  for _ in {1..20}; do
    curl -fs "$API_URL/health" > /dev/null && break
    sleep 0.5
  done
  "$PY" -m scripts.e2e_db api-check "$API_URL"

  (
    cd ../frontend
    # O binário direto: pelo npx, o PID seria o do npx e o `down` deixaria o Vite vivo.
    VITE_API_URL=$API_URL nohup node_modules/.bin/vite --port 5174 --strictPort > ../backend/.e2e/vite.log 2>&1 &
    echo $! > ../backend/.e2e/vite.pid
  )
  for _ in {1..20}; do
    curl -fs http://localhost:5174 > /dev/null && break
    sleep 0.5
  done
  curl -fs http://localhost:5174 > /dev/null
  trap - ERR
  echo "Pronto: http://localhost:5174 (admin $ADMIN_EMAIL; senha em backend/.e2e/env)."
}

case "${1:-}" in
  up) up ;;
  down) teardown ;;
  *)
    echo "Uso: $0 up|down" >&2
    exit 64
    ;;
esac
