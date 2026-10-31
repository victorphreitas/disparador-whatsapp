"""Regras do guarda do banco descartável. Nenhum destes testes abre conexão."""

from typing import Any

import pytest

from scripts.e2e_db import DATABASE, target_problems

SAFE_URL = f"postgresql+asyncpg://u:segredo@localhost:5433/{DATABASE}"
DEV_URL = "postgresql+asyncpg://u:segredo@localhost:5433/disparador"


def problems(**overrides: Any) -> list[str]:
    arguments: dict[str, Any] = {
        "url": SAFE_URL,
        "environment_url": SAFE_URL,
        "protected": {"disparador", "disparador_test"},
        "app_env": "development",
        "wa_provider": "mock",
    }
    return target_problems(**{**arguments, **overrides})


def test_accepts_the_disposable_database() -> None:
    assert problems() == []


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"environment_url": None}, id="variavel_ausente"),
        pytest.param({"environment_url": "  "}, id="variavel_vazia"),
        pytest.param({"url": "", "environment_url": ""}, id="url_vazia"),
        pytest.param({"url": DEV_URL, "environment_url": DEV_URL}, id="desenvolvimento"),
        pytest.param({"environment_url": DEV_URL}, id="ambiente_difere_do_settings"),
        pytest.param({"url": "nao-e-url", "environment_url": "nao-e-url"}, id="url_invalida"),
        pytest.param({"protected": set()}, id="dev_desconhecido"),
        pytest.param({"protected": {DATABASE}}, id="nome_protegido"),
        pytest.param({"app_env": "production"}, id="producao"),
        pytest.param({"wa_provider": "meta"}, id="provedor_real"),
        pytest.param(
            {
                "url": SAFE_URL.replace("localhost", "db.exemplo.com"),
                "environment_url": SAFE_URL.replace("localhost", "db.exemplo.com"),
            },
            id="servidor_remoto",
        ),
        pytest.param(
            {
                "url": SAFE_URL.replace(DATABASE, "disparador_outro_tmp"),
                "environment_url": SAFE_URL.replace(DATABASE, "disparador_outro_tmp"),
            },
            id="outro_descartavel",
        ),
    ],
)
def test_refuses_anything_else(overrides: dict[str, Any]) -> None:
    found = problems(**overrides)

    assert found
    assert "segredo" not in " ".join(found)
