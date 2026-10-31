"""O e2e_stack.sh para na primeira verificação que falha. Roda o script de verdade com um Python falso:
nenhum banco, processo real ou credencial é usado."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "e2e_stack.sh"
FAKE_BIN = """#!/usr/bin/env bash
echo "$*" >> "$CALLS"
count=$(grep -cxF -- "$*" "$CALLS")
if [[ "$*" == "$FAIL_AT" && "$count" == "${FAIL_ON:-1}" ]]; then
  echo "INTERROMPIDO: simulado" >&2
  exit 2
fi
if [[ "$*" == "-m scripts.e2e_db env" ]]; then
  echo "export ADMIN_EMAIL=e2e@example.com"
fi
"""


def fake_tool(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(FAKE_BIN)
    path.chmod(0o755)


@pytest.fixture
def stack(tmp_path: Path) -> Path:
    backend = tmp_path / "backend"
    (backend / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, backend / "scripts" / "e2e_stack.sh")
    fake_tool(backend / ".venv" / "bin" / "python")
    fake_tool(tmp_path / "frontend" / "node_modules" / ".bin" / "vite")
    fake_tool(tmp_path / "bin" / "curl")
    return backend


def run_up(stack: Path, fail_at: str, fail_on: int = 1) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    calls = stack / "calls.log"
    env = {
        **os.environ,
        "PATH": f"{stack.parent / 'bin'}:{os.environ['PATH']}",
        "CALLS": str(calls),
        "FAIL_AT": fail_at,
        "FAIL_ON": str(fail_on),
    }
    result = subprocess.run(
        ["bash", str(stack / "scripts" / "e2e_stack.sh"), "up"],
        cwd=stack,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result, calls.read_text().splitlines()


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
    result, calls = run_up(stack, fail_at, fail_on)

    assert result.returncode != 0
    assert never_reached not in calls
    assert not any("uvicorn" in call for call in calls)
    assert not (stack / ".e2e").exists()


def test_failed_api_check_never_declares_the_stack_ready(stack: Path) -> None:
    result, calls = run_up(stack, "-m scripts.e2e_db api-check http://localhost:8001")

    assert result.returncode != 0
    assert "Pronto" not in result.stdout
    assert not any("vite" in call for call in calls)
    assert not (stack / ".e2e").exists()


def test_control_without_failure_reaches_the_end(stack: Path) -> None:
    result, _calls = run_up(stack, "nenhuma-etapa")

    assert result.returncode == 0, result.stderr
    assert "Pronto" in result.stdout
