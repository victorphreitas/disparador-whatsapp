-- Cria o banco de testes "disparador_test" se ainda não existir.
-- Roda uma única vez, na primeira inicialização do volume (docker-entrypoint-initdb.d),
-- conectado como POSTGRES_USER; por isso o owner é current_user.
SELECT format('CREATE DATABASE disparador_test OWNER %I', current_user)
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'disparador_test')
\gexec
