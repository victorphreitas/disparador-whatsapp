"""O e2e_stack.sh para na primeira verificação que falha. Roda o script de verdade com python, curl e vite
falsos: nenhum banco, porta real ou credencial é usado. Onde importa o encerramento, o "worker" é um
`sleep` de verdade, com a linha de comando de um worker."""

import contextlib
import os
import shlex
import shutil
import signal
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "e2e_stack.sh"
API_URL = "http://127.0.0.1:8002"
WORKER_CMD = ".venv/bin/python -m app.workers.run"

FAKE_PYTHON = """#!/usr/bin/env bash
echo "$*" >> "$CALLS"
count=$(grep -cxF -- "$*" "$CALLS")
if [[ -n "$FAIL_AT" && "$*" == "$FAIL_AT"* && "$count" == "${FAIL_ON:-1}" ]]; then
  echo "INTERROMPIDO: simulado" >&2
  exit 2
fi
case "$*" in
  "-m scripts.e2e_db env"|"-m scripts.e2e_db env --webhooks")
    echo "export DATABASE_URL=fake-e2e"
    echo "export ADMIN_PASSWORD=fake-senha"
    echo "export ADMIN_EMAIL=e2e@example.com"
    ;;
  "-m scripts.e2e_db drop")
    if [[ -n "${WATCH_PID:-}" ]] && kill -0 "$WATCH_PID" 2>/dev/null; then
      echo "drop com worker vivo" >> "$CALLS"
    fi
    ;;
  "-m app.workers.run")
    [[ -n "${WORKER_CRASH:-}" ]] && exit 1
    exec -a "$0 $*" sleep 300
    ;;
esac
exit 0
"""

# Sondagem de porta (--max-time 2) devolve 7, "ninguém escuta", salvo nas portas de BUSY_PORTS.
FAKE_CURL = """#!/usr/bin/env bash
echo "curl $*" >> "$CALLS"
args="$*"
if [[ "$args" == *"--max-time 2 http://localhost:"* ]]; then
  port=${args##*localhost:}
  port=${port%%/*}
  [[ " ${BUSY_PORTS:-} " == *" $port "* ]] && exit 0
  exit 7
fi
exit 0
"""

FAKE_VITE = """#!/usr/bin/env bash
echo "vite $* DATABASE_URL=${DATABASE_URL-ausente} ADMIN_PASSWORD=${ADMIN_PASSWORD-ausente} \
VITE_API_URL=${VITE_API_URL-ausente}" >> "$CALLS"
"""


def write_tool(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)


@pytest.fixture
def stack(tmp_path: Path) -> Path:
    backend = tmp_path / "backend"
    (backend / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, backend / "scripts" / "e2e_stack.sh")
    write_tool(backend / ".venv" / "bin" / "python", FAKE_PYTHON)
    write_tool(tmp_path / "frontend" / "node_modules" / ".bin" / "vite", FAKE_VITE)
    write_tool(tmp_path / "bin" / "curl", FAKE_CURL)
    return backend


@pytest.fixture
def spawned() -> Iterator[list[int]]:
    """PIDs de processos criados pelos testes; os que sobrarem morrem no fim."""
    pids: list[int] = []
    yield pids
    for pid in pids:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


def spawn(spawned: list[int], name: str, *, ignore_term: bool = False) -> int:
    """`sleep` desacoplado do pytest (sem virar zumbi dele), com `name` como linha de comando."""
    trap = "trap '' TERM; " if ignore_term else ""
    script = f"{trap}(exec -a {shlex.quote(name)} sleep 300) >/dev/null 2>&1 & echo $!"
    pid = int(subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout)
    spawned.append(pid)
    return pid


def is_alive(pid: int) -> bool:
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
    return bool(state.strip()) and not state.strip().startswith("Z")


def run(
    stack: Path, command: str, fail_at: str = "", fail_on: int = 1, *options: str, **extra: str
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    calls = stack / "calls.log"
    calls.touch()
    env = {
        **os.environ,
        "PATH": f"{stack.parent / 'bin'}:{os.environ['PATH']}",
        "CALLS": str(calls),
        "FAIL_AT": fail_at,
        "FAIL_ON": str(fail_on),
        "E2E_STOP_SECONDS": "2",
        **extra,
    }
    env.pop("DATABASE_URL", None)
    result = subprocess.run(
        ["bash", str(stack / "scripts" / "e2e_stack.sh"), command, *options],
        cwd=stack,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return result, calls.read_text().splitlines()


def prepare_env(stack: Path) -> None:
    """Estado depois de um `make e2e-up` bem-sucedido, sem processos."""
    (stack / ".e2e").mkdir()
    (stack / ".e2e" / "env").write_text("export DATABASE_URL=fake-e2e\nexport ADMIN_EMAIL=e2e@example.com\n")


def wait_for_call(stack: Path, prefix: str, timeout: float = 10.0) -> list[str]:
    """Processos que o script põe em segundo plano (API, vite) gravam a chamada depois que ele termina,
    porque o curl falso responde na hora: espera a linha aparecer em vez de ler cedo demais."""
    deadline = time.monotonic() + timeout
    while True:
        found = [call for call in (stack / "calls.log").read_text().splitlines() if call.startswith(prefix)]
        if found or time.monotonic() > deadline:
            return found
        time.sleep(0.05)


def python_calls(calls: list[str]) -> list[str]:
    return [call for call in calls if call.startswith("-m ")]


# ---------------- up ----------------


@pytest.mark.parametrize(
    ("fail_at", "fail_on", "never_reached"),
    [
        pytest.param("-m scripts.e2e_db create", 1, "-m alembic upgrade head", id="create"),
        pytest.param("-m scripts.e2e_db check", 1, "-m alembic upgrade head", id="check-antes-da-migration"),
        pytest.param("-m alembic upgrade head", 1, "-m scripts.create_admin", id="migration"),
        pytest.param("-m scripts.e2e_db check", 2, "-m scripts.create_admin", id="check-depois-da-migration"),
    ],
)
def test_failed_check_stops_before_the_next_write(
    stack: Path, fail_at: str, fail_on: int, never_reached: str
) -> None:
    result, calls = run(stack, "up", fail_at, fail_on)

    assert result.returncode != 0
    assert never_reached not in calls
    assert not any("uvicorn" in call for call in calls)
    assert not (stack / ".e2e").exists()


def test_failed_api_check_never_declares_the_stack_ready(stack: Path) -> None:
    result, calls = run(stack, "up", f"-m scripts.e2e_db api-check {API_URL}")

    assert result.returncode != 0
    assert "Pronto" not in result.stdout
    assert not any(call.startswith("vite") for call in calls)
    assert not (stack / ".e2e").exists()


def test_control_without_failure_reaches_the_end(stack: Path) -> None:
    result, calls = run(stack, "up")

    assert result.returncode == 0, result.stderr
    assert "Pronto" in result.stdout
    assert wait_for_call(stack, "-m uvicorn") == ["-m uvicorn app.main:app --host 127.0.0.1 --port 8002"]
    assert f"-m scripts.e2e_db api-check {API_URL}" in calls
    assert not any("8001" in call for call in calls)
    assert not any("app.workers.run" in call for call in calls), "o up não sobe worker"


def test_vite_gets_only_the_api_url(stack: Path) -> None:
    result, _calls = run(stack, "up")

    assert result.returncode == 0, result.stderr
    [vite] = wait_for_call(stack, "vite")
    assert "--port 5174 --strictPort" in vite
    assert f"VITE_API_URL={API_URL}" in vite
    assert "DATABASE_URL=ausente" in vite
    assert "ADMIN_PASSWORD=ausente" in vite


@pytest.mark.parametrize("port", ["8002", "5174"])
def test_busy_port_aborts_before_creating_anything(stack: Path, port: str) -> None:
    result, calls = run(stack, "up", BUSY_PORTS=port)

    assert result.returncode == 2
    assert f"porta {port}" in result.stderr
    assert python_calls(calls) == []
    assert not (stack / ".e2e").exists()


def test_sandbox_port_8001_in_use_does_not_matter(stack: Path) -> None:
    result, _calls = run(stack, "up", BUSY_PORTS="8001")

    assert result.returncode == 0, result.stderr


def test_existing_environment_is_never_reused(stack: Path) -> None:
    prepare_env(stack)

    result, calls = run(stack, "up")

    assert result.returncode == 2
    assert python_calls(calls) == []


# ---------------- worker ----------------


def test_worker_without_e2e_environment_refuses(stack: Path) -> None:
    result, calls = run(stack, "worker")

    assert result.returncode == 2
    assert "make e2e-up" in result.stderr
    assert python_calls(calls) == []


def test_worker_already_registered_refuses(stack: Path) -> None:
    prepare_env(stack)
    (stack / ".e2e" / "worker.pid").write_text("1\n")

    result, calls = run(stack, "worker")

    assert result.returncode == 2
    assert python_calls(calls) == []


def test_worker_never_starts_when_the_database_check_fails(stack: Path) -> None:
    prepare_env(stack)

    result, calls = run(stack, "worker", "-m scripts.e2e_db check")

    assert result.returncode != 0
    assert "-m app.workers.run" not in calls
    assert not (stack / ".e2e" / "worker.pid").exists()


def test_worker_starts_after_check_and_is_confirmed_by_heartbeat(stack: Path, spawned: list[int]) -> None:
    prepare_env(stack)

    result, calls = run(stack, "worker")
    pid = int((stack / ".e2e" / "worker.pid").read_text())
    spawned.append(pid)

    assert result.returncode == 0, result.stderr
    assert python_calls(calls)[0] == "-m scripts.e2e_db check"
    assert f"-m scripts.e2e_db worker-check {pid}" in calls
    assert is_alive(pid)

    result, _calls = run(stack, "worker-stop")

    assert result.returncode == 0, result.stderr
    assert not is_alive(pid)
    assert not (stack / ".e2e" / "worker.pid").exists()


def test_failed_heartbeat_check_stops_the_worker(stack: Path, spawned: list[int]) -> None:
    prepare_env(stack)

    result, calls = run(stack, "worker", "-m scripts.e2e_db worker-check")
    started = [int(line.split()[-1]) for line in calls if line.startswith("-m scripts.e2e_db worker-check")]
    spawned.extend(started)

    assert result.returncode != 0
    assert "Worker ativo" not in result.stdout
    assert started and not is_alive(started[0])
    assert not (stack / ".e2e" / "worker.pid").exists()


def test_worker_that_crashes_on_start_is_reported(stack: Path) -> None:
    prepare_env(stack)

    result, _calls = run(stack, "worker", "-m scripts.e2e_db worker-check", WORKER_CRASH="1")

    assert result.returncode != 0
    assert "Worker ativo" not in result.stdout
    assert not (stack / ".e2e" / "worker.pid").exists()


def test_worker_stop_without_worker_is_harmless(stack: Path) -> None:
    prepare_env(stack)

    result, calls = run(stack, "worker-stop")

    assert result.returncode == 0
    assert python_calls(calls) == []


def test_worker_stop_never_signals_a_reused_pid(stack: Path, spawned: list[int]) -> None:
    prepare_env(stack)
    stranger = spawn(spawned, "outro-programa --porta 9999")
    (stack / ".e2e" / "worker.pid").write_text(f"{stranger}\n")

    result, _calls = run(stack, "worker-stop")

    assert result.returncode == 0, result.stderr
    assert is_alive(stranger)
    assert "outro programa" in result.stderr


def test_worker_stop_fails_and_keeps_the_pid_when_the_worker_ignores_sigterm(
    stack: Path, spawned: list[int]
) -> None:
    prepare_env(stack)
    pid = spawn(spawned, WORKER_CMD, ignore_term=True)
    (stack / ".e2e" / "worker.pid").write_text(f"{pid}\n")

    result, _calls = run(stack, "worker-stop")

    assert result.returncode != 0
    assert "não terminou" in result.stderr
    assert (stack / ".e2e" / "worker.pid").exists()


# ---------------- down ----------------


def test_down_stops_every_process_before_dropping(stack: Path, spawned: list[int]) -> None:
    prepare_env(stack)
    worker = spawn(spawned, WORKER_CMD)
    api = spawn(spawned, ".venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8002")
    vite = spawn(spawned, "node /x/node_modules/.bin/vite --port 5174 --strictPort")
    for name, pid in (("worker", worker), ("api", api), ("vite", vite)):
        (stack / ".e2e" / f"{name}.pid").write_text(f"{pid}\n")

    result, calls = run(stack, "down", WATCH_PID=str(worker))

    assert result.returncode == 0, result.stderr
    assert "-m scripts.e2e_db drop" in calls
    assert "drop com worker vivo" not in calls
    assert not any(is_alive(pid) for pid in (worker, api, vite))
    assert not (stack / ".e2e").exists()


def test_down_keeps_the_database_when_the_worker_does_not_stop(stack: Path, spawned: list[int]) -> None:
    prepare_env(stack)
    pid = spawn(spawned, WORKER_CMD, ignore_term=True)
    (stack / ".e2e" / "worker.pid").write_text(f"{pid}\n")

    result, calls = run(stack, "down")

    assert result.returncode != 0
    assert "Ambiente mantido" in result.stderr
    assert "-m scripts.e2e_db drop" not in calls
    assert (stack / ".e2e" / "env").exists()


def test_down_never_signals_a_reused_pid(stack: Path, spawned: list[int]) -> None:
    prepare_env(stack)
    stranger = spawn(spawned, "outro-programa")
    (stack / ".e2e" / "api.pid").write_text(f"{stranger}\n")

    result, calls = run(stack, "down")

    assert result.returncode == 0, result.stderr
    assert is_alive(stranger)
    assert "-m scripts.e2e_db drop" in calls


def test_down_without_environment_does_not_touch_the_database(stack: Path) -> None:
    result, calls = run(stack, "down")

    assert result.returncode == 0, result.stderr
    assert python_calls(calls) == []


def test_unknown_command_is_rejected(stack: Path) -> None:
    result, calls = run(stack, "drop")

    assert result.returncode == 64
    assert calls == []


def test_down_drops_through_the_guard_only(stack: Path) -> None:
    """O script nunca apaga banco por conta própria: só pelo `e2e_db drop`, que confere antes."""
    text = SCRIPT.read_text()

    assert "DROP DATABASE" not in text.upper()
    assert "psql" not in text
    assert '"$PY" -m scripts.e2e_db drop' in text


# ---------------- modo --webhooks (M2) ----------------


def test_up_without_option_keeps_simulated_webhooks_off(stack: Path) -> None:
    result, calls = run(stack, "up")
    assert result.returncode == 0, result.stderr
    assert "-m scripts.e2e_db env" in calls
    assert "-m scripts.e2e_db env --webhooks" not in calls
    assert "webhooks simulados" not in result.stdout


def test_up_webhooks_asks_the_guard_for_the_webhooks_env(stack: Path) -> None:
    result, calls = run(stack, "up", "", 1, "--webhooks")
    assert result.returncode == 0, result.stderr
    assert "-m scripts.e2e_db env --webhooks" in calls
    assert f"-m scripts.e2e_db api-check {API_URL}" in calls
    assert "webhooks simulados" in result.stdout
    assert not any("8001" in call for call in calls)


def test_up_rejects_unknown_option_before_creating_anything(stack: Path) -> None:
    result, calls = run(stack, "up", "", 1, "--webhook")
    assert result.returncode == 64
    assert python_calls(calls) == []
    assert not (stack / ".e2e").exists()
