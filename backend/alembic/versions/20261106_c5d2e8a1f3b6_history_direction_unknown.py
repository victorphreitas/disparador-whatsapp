"""M8.0: direção desconhecida no histórico (messages.direction aceita 'unknown')

Revision ID: c5d2e8a1f3b6
Revises: b4e8f1c2d9a7
Create Date: 2026-11-06 18:00:00

Aditiva: só amplia o CHECK de `messages.direction` de ('in', 'out') para ('in', 'out', 'unknown').
Nenhuma linha existente muda. 'unknown' é usado apenas por mensagens do histórico da coexistência sem prova
de direção, que ficam em revisão.

Rollback: o downgrade volta o CHECK para ('in', 'out') e RECUSA se houver linha 'unknown' (convertê-la em
entrada ou saída seria inventar a direção). Resolva as linhas em revisão antes. Em produção, o mesmo
procedimento das outras migrações: backup verificado antes, downgrade só com autorização expressa.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c5d2e8a1f3b6"
down_revision: str | Sequence[str] | None = "b4e8f1c2d9a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_messages_direction"), "messages", type_="check")
    op.create_check_constraint(
        op.f("ck_messages_direction"), "messages", "direction IN ('in', 'out', 'unknown')"
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM messages WHERE direction = 'unknown') THEN
                RAISE EXCEPTION 'downgrade recusado: há mensagens com direção unknown em revisão'
                    USING ERRCODE = 'check_violation';
            END IF;
        END $$;
        """
    )
    op.drop_constraint(op.f("ck_messages_direction"), "messages", type_="check")
    op.create_check_constraint(op.f("ck_messages_direction"), "messages", "direction IN ('in', 'out')")
