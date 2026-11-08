#!/usr/bin/env bash
# Ambiente de validação manual num banco descartável, exclusivamente com o provedor mock:
#   up           API em 127.0.0.1:8002 e Vite em localhost:5174, sem worker.
#   up --webhooks  Igual, com webhooks simulados do mock (só para a API 8002) e processador de eventos no
#                  worker (M2). Explícito: sem a opção, webhooks e processador ficam desligados.
#   worker       Worker do mock no mesmo banco, depois de conferir a conexão e o heartbeat.
#   worker-stop  Para só o worker (SIGTERM: ele devolve à fila o que reivindicou e não enviou).
#   down         Para worker, API e Vite e apaga o banco descartável.
# A porta 8001 fica para a API do sandbox, para onde aponta o túnel do ngrok: nada aqui toca nela.
# Cada etapa de escrita só roda depois de scripts/e2e_db.py confirmar a conexão efetiva.
# Uso: make e2e-up | make e2e-up-webhooks | make e2e-worker | make e2e-worker-stop | make e2e-down
set -euo pipefail
umask 077

cd "$(dirname "$0")/.."
PY=.venv/bin/python
API_PORT=8002
VITE_PORT=5174
API_URL=http://127.0.0.1:$API_PORT
VITE_URL=http://localhost:$VITE_PORT
STOP_SECONDS=${E2E_STOP_SECONDS:-15}

# Trecho da linha de comando de cada processo. Um PID gravado antes (ex.: antes de reiniciar a máquina) pode
# ter sido reaproveitado por outro programa: só recebe sinal o processo cuja linha de comando confere.
API_CMD="-m uvicorn app.main:app"
VITE_CMD="vite --port $VITE_PORT"
WORKER_CMD="-m app.workers.run"

port_free() {
  # curl sai com 7 quando ninguém escuta na porta. Qualquer outro resultado conta como ocupada.
  local status=0
  curl -s -o /dev/null --max-time 2 "http://localhost:$1/" || status=$?
  [[ $status -eq 7 ]]
}

alive() {
  local state
  state=$(ps -o stat= -p "$1" 2>/dev/null) || return 1
  [[ $state != Z* ]]
}

# Imprime o PID do arquivo se o processo ainda existe e é o esperado.
owned_pid() {
  local pid_file=$1 expected=$2 pid args
  pid=$(<"$pid_file")
  if [[ ! $pid =~ ^[0-9]+$ ]]; then
    echo "Aviso: PID inválido em $pid_file, ignorado." >&2
    return 1
  fi
  alive "$pid" || return 1
  args=$(ps -o args= -p "$pid" 2>/dev/null) || return 1
  if [[ $args != *"$expected"* ]]; then
    echo "Aviso: o PID $pid de $pid_file agora é outro programa; não recebe sinal." >&2
    return 1
  fi
  echo "$pid"
}

# Para o processo do arquivo com SIGTERM. Se ele não terminar no prazo, falha e mantém o arquivo.
stop_process() {
  local pid_file=$1 expected=$2 pid
  [[ -f $pid_file ]] || return 0
  if pid=$(owned_pid "$pid_file" "$expected"); then
    kill -TERM "$pid" 2>/dev/null || true
    for _ in $(seq 1 $((STOP_SECONDS * 2))); do
      alive "$pid" || break
      sleep 0.5
    done
    if alive "$pid"; then
      echo "INTERROMPIDO: o processo $pid ($pid_file) não terminou em ${STOP_SECONDS} s." >&2
      return 1
    fi
  fi
  rm -f "$pid_file"
}

teardown() {
  # O worker primeiro: parado, ele não reivindica mais nada. Se algum processo não parar, o banco fica.
  if ! stop_process .e2e/worker.pid "$WORKER_CMD" \
    || ! stop_process .e2e/api.pid "$API_CMD" \
    || ! stop_process .e2e/vite.pid "$VITE_CMD"; then
    echo "Ambiente mantido: pare o processo indicado e rode make e2e-down de novo." >&2
    return 1
  fi
  if [[ -f .e2e/env ]]; then
    # shellcheck disable=SC1091
    source .e2e/env
    # O drop confere conexão efetiva e marcador antes de apagar (scripts/e2e_db.py).
    "$PY" -m scripts.e2e_db drop || echo "Banco descartável mantido: confira a mensagem acima." >&2
  fi
  rm -f .e2e/env .e2e/api.log .e2e/vite.log .e2e/worker.log
  if [[ -d .e2e ]]; then
    rmdir .e2e
  fi
}

up() {
  local mode=${1:-}
  if [[ -n $mode && $mode != --webhooks ]]; then
    echo "INTERROMPIDO: opção desconhecida: $mode (use --webhooks)." >&2
    exit 64
  fi
  if [[ -e .e2e ]]; then
    echo "INTERROMPIDO: ambiente já existe. Rode make e2e-down." >&2
    exit 2
  fi
  for port in "$API_PORT" "$VITE_PORT"; do
    if ! port_free "$port"; then
      echo "INTERROMPIDO: a porta $port já está em uso. Nada foi criado." >&2
      exit 2
    fi
  done
  mkdir .e2e
  trap 'echo "Falhou: desfazendo." >&2; teardown' ERR

  # shellcheck disable=SC2086  # $mode vazio some de propósito
  "$PY" -m scripts.e2e_db env $mode > .e2e/env
  # shellcheck disable=SC1091
  source .e2e/env
  "$PY" -m scripts.e2e_db create
  "$PY" -m scripts.e2e_db check
  "$PY" -m alembic upgrade head
  "$PY" -m scripts.e2e_db check
  "$PY" -m scripts.create_admin

  nohup "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT" > .e2e/api.log 2>&1 &
  echo $! > .e2e/api.pid
  for _ in {1..20}; do
    curl -fs "$API_URL/health" > /dev/null && break
    sleep 0.5
  done
  "$PY" -m scripts.e2e_db api-check "$API_URL"

  (
    cd ../frontend
    # O binário direto: pelo npx, o PID seria o do npx e o `down` deixaria o Vite vivo.
    # O Vite só recebe a URL da API: a URL do banco e a senha do admin não chegam a ele.
    VITE_API_URL=$API_URL nohup env -u DATABASE_URL -u ADMIN_PASSWORD \
      node_modules/.bin/vite --port "$VITE_PORT" --strictPort > ../backend/.e2e/vite.log 2>&1 &
    echo $! > ../backend/.e2e/vite.pid
  )
  for _ in {1..20}; do
    curl -fs "$VITE_URL" > /dev/null && break
    sleep 0.5
  done
  curl -fs "$VITE_URL" > /dev/null
  trap - ERR
  if [[ $mode == --webhooks ]]; then
    echo "Modo webhooks simulados: o worker processa os eventos do mock (EVENT_PROCESSOR_ENABLED=true)."
  fi
  echo "Pronto: $VITE_URL (API $API_URL; admin $ADMIN_EMAIL; senha em backend/.e2e/env). Worker: make e2e-worker."
}

worker() {
  if [[ ! -f .e2e/env ]]; then
    echo "INTERROMPIDO: ambiente E2E não encontrado. Rode make e2e-up antes." >&2
    exit 2
  fi
  if [[ -f .e2e/worker.pid ]]; then
    echo "INTERROMPIDO: já há um worker registrado. Rode make e2e-worker-stop." >&2
    exit 2
  fi
  # shellcheck disable=SC1091
  source .e2e/env
  "$PY" -m scripts.e2e_db check
  trap 'echo "Falhou: parando o worker." >&2; stop_process .e2e/worker.pid "$WORKER_CMD"' ERR
  nohup "$PY" -m app.workers.run > .e2e/worker.log 2>&1 &
  echo $! > .e2e/worker.pid
  "$PY" -m scripts.e2e_db worker-check "$(<.e2e/worker.pid)"
  trap - ERR
  echo "Worker ativo (PID $(<.e2e/worker.pid)); log em backend/.e2e/worker.log. Parar: make e2e-worker-stop."
}

worker_stop() {
  if [[ ! -f .e2e/worker.pid ]]; then
    echo "Nenhum worker registrado."
    return 0
  fi
  stop_process .e2e/worker.pid "$WORKER_CMD"
  echo "Worker parado."
}

case "${1:-}" in
  up) up "${2:-}" ;;
  worker) worker ;;
  worker-stop) worker_stop ;;
  down) teardown ;;
  *)
    echo "Uso: $0 up [--webhooks]|worker|worker-stop|down" >&2
    exit 64
    ;;
esac
