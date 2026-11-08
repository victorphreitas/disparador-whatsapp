#!/bin/bash
# Produção (M7.1): papéis do banco, executado UMA vez, na criação do volume (docker-entrypoint-initdb.d).
#   pulso_owner  dono do banco e do schema public; usado SÓ pela etapa de migração (serviço `migrate`)
#   pulso_app    API, worker e ferramentas: só SELECT/INSERT/UPDATE/DELETE e sequências; sem DDL
# Nenhum dos dois é superusuário. O superusuário (POSTGRES_USER) fica só para manutenção.
set -euo pipefail
: "${PULSO_OWNER_PASSWORD:?PULSO_OWNER_PASSWORD obrigatório}"
: "${PULSO_APP_PASSWORD:?PULSO_APP_PASSWORD obrigatório}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v db="$POSTGRES_DB" -v owner_pw="$PULSO_OWNER_PASSWORD" -v app_pw="$PULSO_APP_PASSWORD" <<'SQL'
CREATE ROLE pulso_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'owner_pw';
CREATE ROLE pulso_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'app_pw';
ALTER DATABASE :"db" OWNER TO pulso_owner;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"db" TO pulso_app;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO pulso_app;
ALTER DEFAULT PRIVILEGES FOR ROLE pulso_owner IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO pulso_app;
ALTER DEFAULT PRIVILEGES FOR ROLE pulso_owner IN SCHEMA public
  GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO pulso_app;
SQL
