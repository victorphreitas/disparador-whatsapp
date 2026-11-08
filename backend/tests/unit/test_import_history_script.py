"""M8.3: regras do script de importação que não precisam de banco. Tudo fictício."""

import json
from pathlib import Path

import pytest

from app.core.config import get_settings
from scripts import e2e_db, import_history, test_db
from scripts.synthetic_history import Spec, generate

LOCAL = "postgresql+asyncpg://u:p@localhost:5433"
PROTECTED = {"disparador", "disparador_test", "postgres"}


def problems(
    name: str, *, host: str = "localhost", app_env: str = "test", confirm: str | None = None
) -> list[str]:
    return import_history.target_problems(
        f"postgresql+asyncpg://u:p@{host}:5433/{name}",
        protected=PROTECTED,
        app_env=app_env,
        confirm=name if confirm is None else confirm,
    )


def test_disposable_names_pass() -> None:
    assert problems("disparador_it_0123456789ab_test") == []
    assert problems("disparador_e2e_tmp") == []


@pytest.mark.parametrize(
    ("kwargs", "fragment"),
    [
        ({"name": "disparador"}, "protegido"),
        ({"name": "disparador_test"}, "protegido"),
        ({"name": "minha_base"}, "descartável"),
        ({"name": "disparador_it_0123456789ab_test", "host": "db.exemplo.com"}, "local"),
        ({"name": "disparador_it_0123456789ab_test", "app_env": "production"}, "production"),
        ({"name": "disparador_it_0123456789ab_test", "confirm": "outro"}, "confirm-database"),
    ],
)
def test_target_rules_refuse(kwargs: dict[str, str], fragment: str) -> None:
    found = problems(**kwargs)
    assert found and any(fragment in problem for problem in found)
    assert not any("p@" in problem for problem in found)  # nunca a URL/senha


def test_protected_list_includes_the_env_databases() -> None:
    assert {
        "disparador",
        "disparador_test",
        "disparador_sandbox",
        "postgres",
    } <= import_history.protected_databases()


@pytest.mark.parametrize(
    ("current", "marker", "ok"),
    [
        ("disparador_it_0123456789ab_test", test_db.MARKER, True),
        ("disparador_e2e_tmp", e2e_db.MARKER, True),
        ("disparador_it_0123456789ab_test", None, False),
        ("disparador_it_0123456789ab_test", e2e_db.MARKER, False),  # marcador de outro tipo de descartável
        ("disparador", test_db.MARKER, False),  # marcador copiado para um nome não descartável
    ],
)
def test_marker_must_match_the_disposable_kind(current: str, marker: str | None, ok: bool) -> None:
    assert (import_history.marker_problems(current=current, marker=marker, confirm=current) == []) is ok


def test_connecting_modes_never_fall_back_to_env(tmp_path: Path) -> None:
    path = tmp_path / "f.json"
    with pytest.raises(SystemExit):
        import_history.parse_args(["--file", str(path), "--apply"])
    with pytest.raises(SystemExit):
        import_history.parse_args(["--resume", "1"])
    with pytest.raises(SystemExit):
        import_history.parse_args(
            ["--file", str(path), "--database-url", f"{LOCAL}/x"]
        )  # verificar não conecta
    with pytest.raises(SystemExit):
        import_history.parse_args(["--file", str(path), "--batch-size", "0"])
    with pytest.raises(SystemExit):
        import_history.parse_args(["--file", str(path), "--onboarded-at", "2026-11-20T13:05:00"])  # sem fuso
    args = import_history.parse_args(["--file", str(path)])
    assert not args.apply and args.database_url is None


async def test_verify_mode_reads_only_the_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    settings = get_settings().model_copy(update={"wa_provider": "mock"})
    body, expected = generate(Spec(threads=3, messages=4, chunk_size=5))
    good = tmp_path / "bom.json"
    good.write_bytes(body)
    assert await import_history.run(settings, import_history.parse_args(["--file", str(good)])) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["mode"] == "verify" and report["file"]["messages"]["in_file"] == expected.items
    printed = json.dumps(report)
    assert "wamid." not in printed and "552199" not in printed

    bad = tmp_path / "vazio.json"
    bad.write_bytes(b"")
    assert await import_history.run(settings, import_history.parse_args(["--file", str(bad)])) == 2
    assert json.loads(capsys.readouterr().out)["file"]["code"] == "history_file_empty"


def test_generator_is_deterministic_and_fictional() -> None:
    first, expected = generate(Spec(threads=5, messages=5, seed=1))
    again, _ = generate(Spec(threads=5, messages=5, seed=1))
    assert first == again and expected.items == 27 and expected.distinct_messages == 25
    document = json.loads(first)
    assert document["format"] == "pulso.history.canonical/1"
    numbers = {t["id"] for chunk in document["history"] for t in chunk.get("threads", [])}
    assert numbers and all(number.startswith("552199") for number in numbers)
