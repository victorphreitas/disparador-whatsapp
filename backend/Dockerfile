# syntax=docker/dockerfile:1
# Imagem única do backend (M7.1): API (uvicorn), worker, migração (alembic) e ferramentas.
# Reprodutível: imagem base fixada por digest e dependências do requirements.txt travadas pelo
# requirements.lock.txt (as mesmas versões dos testes). Sem segredos: a config vem do ambiente em runtime.
ARG PYTHON_IMAGE=python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df

FROM ${PYTHON_IMAGE} AS build
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1
RUN python -m venv /opt/venv
COPY requirements.txt requirements.lock.txt /tmp/req/
RUN /opt/venv/bin/pip install --no-compile -r /tmp/req/requirements.txt -c /tmp/req/requirements.lock.txt \
 && /opt/venv/bin/pip check

FROM ${PYTHON_IMAGE} AS runtime
ARG PULSO_VERSION=dev
LABEL org.opencontainers.image.title="pulso-backend" \
      org.opencontainers.image.revision="${PULSO_VERSION}"
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PULSO_VERSION=${PULSO_VERSION}
RUN groupadd --system --gid 10001 pulso \
 && useradd --system --uid 10001 --gid pulso --home-dir /app --no-create-home --shell /usr/sbin/nologin pulso
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY scripts ./scripts
COPY docker/entrypoint.sh ./docker/entrypoint.sh
# Bytecode gerado no build: o contêiner roda com o sistema de arquivos só de leitura.
RUN python -m compileall -q /opt/venv /app/app /app/alembic /app/scripts \
 && chmod 0555 /app/docker/entrypoint.sh
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--no-server-header"]
