"""Validação pós-opt-out com o código do app, numa transação SEMPRE desfeita (ROLLBACK).

0 requisições externas: o provedor nunca é criado. Não imprime telefone, wamid nem conteúdo.
 A) Elegibilidade: os predicados do portão do sender (find_suppression, opt_in_status) e o import
    de CSV real (import_recipients) com opt_in=sim para o mesmo número.
 B) Resposta posterior ("oi" sintético, id local novo) passa pelo apply_inbound real: o contato
    precisa continuar opted_out e com exatamente 1 supressão.
"""

import asyncio
import copy
import time

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.models import Campaign, Contact, Suppression, WaEvent
from app.models.enums import OptInStatus, WaEventResult
from app.schemas.campaigns import RecipientMappingIn
from app.services.campaign_recipients import import_recipients
from app.services.contacts import find_suppression
from app.services.csv_import import read_csv
from app.services.inbound import apply_inbound
from app.webhooks.parser import parse


async def main() -> None:
    settings = Settings()
    engine = create_async_engine(settings.database_url.get_secret_value())
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        session: AsyncSession
        trans = await session.begin()
        try:
            assert (await session.scalar(text("select current_database()"))) == "disparador_sbx_20261106_tmp"
            contact_id = await session.scalar(text("select allowed_contact_id from sbx_guard_config"))
            contact = await session.get(Contact, contact_id)
            assert contact is not None
            print("A1 contato opt_in_status:", contact.opt_in_status.value)
            print("A2 find_suppression (portão do sender):", (await find_suppression(session, contact.phone_e164)) is not None)
            gate_refuses = (await find_suppression(session, contact.phone_e164)) is not None or (
                contact.opt_in_status is not OptInStatus.OPTED_IN
            )
            print("A3 portão do sender recusaria antes do POST:", gate_refuses)

            # A4: import real de CSV numa campanha rascunho criada dentro da transação.
            campaign = await session.get(Campaign, 1)
            assert campaign is not None
            await session.execute(text("update campaigns set status='draft' where id=1"))
            await session.refresh(campaign)
            csv_bytes = f"telefone,opt_in\n{contact.phone_e164},sim\n".encode()
            table = read_csv(csv_bytes)
            mapping = RecipientMappingIn.model_validate(
                {"phone_col": "telefone", "opt_in_col": "opt_in", "template": {"mode": "fixed", "template_id": 1}}
            )
            result = await import_recipients(
                session, campaign, table, mapping, settings=settings, source="sbx:rollback-check"
            )
            print("A4 import CSV com opt_in=sim -> valid:", result.valid, "skipped:", result.skipped,
                  "motivos:", sorted(result.by_reason))
            await session.refresh(contact)
            print("A5 opt_in_status depois do CSV opt_in=sim:", contact.opt_in_status.value)

            # B: resposta posterior sintética pelo apply_inbound real.
            src = await session.scalar(text("select payload from webhook_events where id = 16"))
            payload = copy.deepcopy(src)
            msg = payload["entry"][0]["changes"][0]["value"]["messages"][0]
            msg["id"] = "wamid.SBX.LOCAL.POSTOPTOUT"
            msg["timestamp"] = str(int(time.time()))
            msg["text"] = {"body": "oi"}
            parsed = [p for p in parse(payload) if p.info is not None][0]
            ev = WaEvent(webhook_event_id=16, event_key=parsed.key, kind=parsed.kind, wamid=parsed.wamid,
                         occurred_at=parsed.occurred_at, result=WaEventResult.RECORDED, data=parsed.data)
            session.add(ev)
            await session.flush()
            proj = await apply_inbound(session, settings, ev, parsed.info)  # type: ignore[arg-type]
            await session.flush()
            await session.refresh(contact)
            n_supp = await session.scalar(select(func.count()).select_from(Suppression))
            print("B1 projeção da resposta posterior:", proj.result.value, proj.detail)
            print("B2 opt_in_status depois da resposta:", contact.opt_in_status.value)
            print("B3 supressões depois da resposta:", n_supp)
        finally:
            await trans.rollback()
            print("ROLLBACK feito")
    await engine.dispose()


asyncio.run(main())
