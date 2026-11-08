"""M8.4: completude do provedor (erros do provedor por chunk e o estado `unavailable`)

Revision ID: e9a4b6c1d3f5
Revises: d7e3f9b2a4c8
Create Date: 2026-11-07 10:00:00

Aditiva:
- `history_import_chunks.provider_error_count` (inteiro, padrão 0): quantos itens `errors[]` o provedor mandou
  no chunk. A recusa da empresa (2593109) continua em `declined`; os demais erros não tinham onde ficar e o
  evento `er:` é deduplicado entre importações, então não servia para contar por importação.
- `history_imports.provider_status` aceita `unavailable`: o provedor só mandou erros (sem 2593109) e nenhuma
  mensagem nem progresso.

Rollback: o downgrade RECUSA se houver chunk com `provider_error_count > 0` ou importação
`unavailable` (apagar a coluna perderia o dado; trocar o estado inventaria outro). Sem esses dados, remove a
coluna e volta o CHECK. Em produção, o mesmo procedimento das outras migrações: backup verificado antes,
downgrade só com autorização expressa.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e9a4b6c1d3f5"
down_revision: str | Sequence[str] | None = "d7e3f9b2a4c8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BEFORE = ("unknown", "complete", "incomplete", "declined")
AFTER = (*BEFORE, "unavailable")


def _statuses(values: tuple[str, ...]) -> str:
    return "provider_status IN (" + ", ".join(f"'{value}'" for value in values) + ")"


def upgrade() -> None:
    op.add_column(
        "history_import_chunks",
        sa.Column("provider_error_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_history_import_chunks_provider_errors_non_negative"),
        "history_import_chunks",
        "provider_error_count >= 0",
    )
    op.drop_constraint(op.f("ck_history_imports_provider_status"), "history_imports", type_="check")
    op.create_check_constraint(
        op.f("ck_history_imports_provider_status"), "history_imports", _statuses(AFTER)
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM history_import_chunks WHERE provider_error_count > 0)
               OR EXISTS (SELECT 1 FROM history_imports WHERE provider_status = 'unavailable')
            THEN
                RAISE EXCEPTION 'downgrade recusado: há erros do provedor ou importação unavailable (M8.4)'
                    USING ERRCODE = 'check_violation';
            END IF;
        END $$;
        """
    )
    op.drop_constraint(op.f("ck_history_imports_provider_status"), "history_imports", type_="check")
    op.create_check_constraint(
        op.f("ck_history_imports_provider_status"), "history_imports", _statuses(BEFORE)
    )
    op.drop_constraint(
        op.f("ck_history_import_chunks_provider_errors_non_negative"), "history_import_chunks", type_="check"
    )
    op.drop_column("history_import_chunks", "provider_error_count")
