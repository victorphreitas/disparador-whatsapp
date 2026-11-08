"""Estado operacional em system_status: heartbeats, limite de 24h, alertas e contadores GLOBAIS (M3).

Tudo aqui vale para o sistema inteiro, com qualquer número de workers e processos: nada é contado em memória.
- Heartbeat: uma chave por worker (`worker:<id>`), com o horário do RELÓGIO DO BANCO (hosts diferentes não
  discordam). A chave legada `worker_heartbeat` continua sendo gravada (último heartbeat de qualquer worker).
- Erros de template seguidos por campanha (`template_fatal:<campanha>`): incremento atômico; um envio aceito
  da campanha, em qualquer worker, zera.
- 130429 repetido por número (`rate_limit_hits:<número>`): janela fixa no relógio do sender; o alerta sai uma
  única vez por janela, decidido sob o lock da linha.
- Alertas: lista única (últimos MAX_ALERTS), acrescentada sob lock da linha.
"""

import json
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SystemStatus

HEARTBEAT = "worker_heartbeat"
WORKER_PREFIX = "worker:"
MESSAGING_LIMIT = "messaging_limit"
ALERTS = "alerts"
TEMPLATE_FATAL_PREFIX = "template_fatal:"
RATE_LIMIT_HITS_PREFIX = "rate_limit_hits:"
MAX_ALERTS = 50
HEARTBEAT_SECONDS = 15.0
WORKER_SILENT_AFTER_SECONDS = 45  # 3 heartbeats perdidos: "sem sinal"
WORKER_PRUNE_AFTER = timedelta(days=1)

_ENSURE = text(
    "INSERT INTO system_status (key, value) VALUES (:key, '{}'::jsonb) ON CONFLICT (key) DO NOTHING"
)

_HEARTBEAT = text(
    """
    INSERT INTO system_status (key, value, updated_at)
    VALUES (:key, CAST(:info AS jsonb) || jsonb_build_object('at', clock_timestamp()), clock_timestamp())
    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at
    RETURNING value
    """
)
_PRUNE_WORKERS = text(
    """
    DELETE FROM system_status
    WHERE key LIKE 'worker:%'
      AND (value->>'at')::timestamptz < clock_timestamp() - make_interval(secs => :age)
    """
)
_BUMP_TEMPLATE_FATAL = text(
    """
    INSERT INTO system_status (key, value, updated_at)
    VALUES (:key, jsonb_build_object('count', 1, 'last_at', CAST(:at AS text)), clock_timestamp())
    ON CONFLICT (key) DO UPDATE SET
        value = jsonb_build_object(
            'count', COALESCE((system_status.value->>'count')::int, 0) + 1, 'last_at', CAST(:at AS text)
        ),
        updated_at = clock_timestamp()
    RETURNING (value->>'count')::int
    """
)
_RATE_LIMIT_HIT = text(
    """
    INSERT INTO system_status (key, value, updated_at)
    VALUES (
        :key,
        jsonb_build_object(
            'window_start', CAST(:at AS text), 'last_at', CAST(:at AS text), 'count', 1, 'alerted', false
        ),
        clock_timestamp()
    )
    ON CONFLICT (key) DO UPDATE SET
        value = CASE
            WHEN (system_status.value->>'window_start')::timestamptz
                 <= CAST(CAST(:at AS text) AS timestamptz) - make_interval(secs => :window)
            THEN EXCLUDED.value
            ELSE system_status.value || jsonb_build_object(
                'count', (system_status.value->>'count')::int + 1, 'last_at', CAST(:at AS text)
            )
        END,
        updated_at = clock_timestamp()
    RETURNING (value->>'count')::int AS hits, (value->>'alerted')::boolean AS alerted
    """
)
_MARK_ALERTED = text(
    "UPDATE system_status SET value = value || '{\"alerted\": true}'::jsonb WHERE key = :key"
)


async def set_status(session: AsyncSession, key: str, value: dict[str, Any]) -> None:
    stmt = insert(SystemStatus).values(key=key, value=value)
    await session.execute(
        stmt.on_conflict_do_update(index_elements=[SystemStatus.key], set_={"value": stmt.excluded.value})
    )


async def add_alert(
    session: AsyncSession,
    *,
    at: datetime,
    message: str,
    campaign_id: int | None = None,
    code: int | None = None,
) -> None:
    """Acrescenta um alerta (mantém os últimos MAX_ALERTS). Não faz commit.

    A linha é criada antes do lock: dois workers no primeiro alerta não leem "vazio" ao mesmo tempo (um
    sobrescreveria o outro); o segundo espera o lock e vê o alerta do primeiro.
    """
    await session.execute(_ENSURE, {"key": ALERTS})
    row = await session.scalar(
        select(SystemStatus)
        .where(SystemStatus.key == ALERTS)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    items: list[dict[str, Any]] = list((row.value if row else {}).get("items", []))
    items.append({"at": at.isoformat(), "campaign_id": campaign_id, "code": code, "message": message})
    await set_status(session, ALERTS, {"items": items[-MAX_ALERTS:]})


# ---------------- heartbeats ----------------


async def write_heartbeat(session: AsyncSession, worker_id: str, info: dict[str, Any]) -> dict[str, Any]:
    """Heartbeat deste worker (relógio do banco) e o legado; apaga workers sumidos há mais de um dia."""
    value: dict[str, Any] = (
        await session.execute(
            _HEARTBEAT,
            {"key": f"{WORKER_PREFIX}{worker_id}", "info": json.dumps(info | {"worker_id": worker_id})},
        )
    ).scalar_one()
    await set_status(session, HEARTBEAT, value)
    await session.execute(_PRUNE_WORKERS, {"age": WORKER_PRUNE_AFTER.total_seconds()})
    return value


async def mark_worker_stopped(session: AsyncSession, worker_id: str) -> None:
    await session.execute(
        text(
            "UPDATE system_status SET value = value || jsonb_build_object('stopped_at', clock_timestamp()) "
            "WHERE key = :key"
        ),
        {"key": f"{WORKER_PREFIX}{worker_id}"},
    )


# ---------------- contadores globais ----------------


def template_fatal_key(campaign_id: int) -> str:
    return f"{TEMPLATE_FATAL_PREFIX}{campaign_id}"


async def bump_template_fatal(session: AsyncSession, campaign_id: int, at: datetime) -> int:
    """+1 erro de template seguido na campanha, somando todos os workers. Devolve o total."""
    count = await session.scalar(
        _BUMP_TEMPLATE_FATAL, {"key": template_fatal_key(campaign_id), "at": at.isoformat()}
    )
    return int(count or 0)


async def clear_template_fatal(session: AsyncSession, campaign_id: int) -> None:
    """Zera a sequência (envio aceito ou campanha pausada). Sem linha, não faz nada nem trava nada."""
    await session.execute(
        text("DELETE FROM system_status WHERE key = :key"), {"key": template_fatal_key(campaign_id)}
    )


def rate_limit_key(number_key: str) -> str:
    return f"{RATE_LIMIT_HITS_PREFIX}{number_key}"


async def record_rate_limit_hit(
    session: AsyncSession, number_key: str, at: datetime, *, window: timedelta, threshold: int
) -> int | None:
    """Conta um 130429 do número na janela. Devolve o total quando ESTA chamada deve alertar (uma vez por
    janela, em todo o sistema: a linha fica travada até o commit de quem chamou); senão None."""
    key = rate_limit_key(number_key)
    row = (
        await session.execute(
            _RATE_LIMIT_HIT, {"key": key, "at": at.isoformat(), "window": window.total_seconds()}
        )
    ).one()
    if row.hits >= threshold and not row.alerted:
        await session.execute(_MARK_ALERTED, {"key": key})
        return int(row.hits)
    return None
