# syntax=docker/dockerfile:1
# Imagem "web" (M7.1): build do React (Vite) servido pelo Caddy, que também é o reverse proxy da API.
# Reprodutível: imagens base fixadas por digest e `npm ci` sobre o package-lock.json.
# O Caddyfile vem do contexto adicional `caddyconf` (infra/caddy), declarado no docker-compose.prod.yml.
ARG NODE_IMAGE=node:22-bookworm-slim@sha256:5ec23b7c622b00547753bc6ffd78085dd868a68aeb41c8e0a1418f033e13d96d
ARG CADDY_IMAGE=caddy:2-alpine@sha256:78bd35025c7ba85961dd149ae670315129954e77abe2383ac47c89106b35ade9

FROM ${NODE_IMAGE} AS build
ENV npm_config_audit=false \
    npm_config_fund=false \
    npm_config_update_notifier=false
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Origem pública da API (ex.: https://api.exemplo.com.br). Fica gravada no JS: um build por ambiente.
ARG VITE_API_URL
RUN test -n "${VITE_API_URL}" || { echo "VITE_API_URL é obrigatório no build" >&2; exit 1; }
RUN npm run build

FROM ${CADDY_IMAGE} AS web
ARG PULSO_VERSION=dev
LABEL org.opencontainers.image.title="pulso-web" \
      org.opencontainers.image.revision="${PULSO_VERSION}"
# Usuário sem privilégio; /data (certificados) e /config pertencem a ele, e o volume nomeado herda isso.
RUN addgroup -S -g 10002 pulsoweb \
 && adduser -S -D -H -u 10002 -G pulsoweb pulsoweb \
 && mkdir -p /data/caddy /config/caddy \
 && chown -R pulsoweb:pulsoweb /data /config
COPY --from=caddyconf Caddyfile /etc/caddy/Caddyfile
COPY --from=build /build/dist /srv
# Confere a sintaxe do Caddyfile no build, com valores fictícios (nenhum certificado é pedido aqui).
RUN PULSO_APP_HOST=app.example.invalid PULSO_API_HOST=api.example.invalid \
    PULSO_API_ORIGIN=https://api.example.invalid PULSO_TLS=internal \
    caddy adapt --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null
USER 10002:10002
