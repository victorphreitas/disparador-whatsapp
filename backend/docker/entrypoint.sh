#!/bin/sh
# Entrypoint da imagem do backend (M7.1). API, worker e ferramentas só iniciam com o banco no head do código.
# A migração é etapa separada (serviço `migrate`, que troca este entrypoint por `alembic`).
set -eu
python -m app.core.schema_guard
exec "$@"
