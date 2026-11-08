-- Trava de homologação, SÓ no banco temporário disparador_sbx_20261106_tmp.
-- Não é migration e não toca o código: é apagada junto com o banco (C8).
\set ON_ERROR_STOP on
BEGIN;
DO $$ BEGIN
  IF current_database() <> 'disparador_sbx_20261106_tmp'
     OR coalesce(shobj_description((SELECT oid FROM pg_database WHERE datname = current_database()), 'pg_database'), '')
        <> 'disparador-sandbox-descartavel' THEN
    RAISE EXCEPTION 'sbx-guard: banco errado, abortado';
  END IF;
END $$;

CREATE TABLE sbx_guard_config (
  singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
  allowed_contact_id bigint NOT NULL REFERENCES contacts(id),
  max_authorizations integer NOT NULL CHECK (max_authorizations BETWEEN 0 AND 1)
);
CREATE TABLE sbx_guard_authorizations (
  id serial PRIMARY KEY,
  recipient_id bigint NOT NULL,
  contact_id bigint NOT NULL,
  at timestamptz NOT NULL DEFAULT now()
);

-- O contato autorizado é o remetente do "oi": tem de existir exatamente 1 contato com mensagem recebida.
DO $$ DECLARE n int; BEGIN
  SELECT count(DISTINCT contact_id) INTO n FROM messages WHERE direction = 'in';
  IF n <> 1 THEN RAISE EXCEPTION 'sbx-guard: esperado 1 remetente de entrada, achou %', n; END IF;
END $$;
-- Começa com 0 autorizações liberadas: o envio só é armado por um UPDATE explícito, depois da autorização.
INSERT INTO sbx_guard_config (allowed_contact_id, max_authorizations)
SELECT DISTINCT contact_id, 0 FROM messages WHERE direction = 'in';

CREATE FUNCTION sbx_guard_recipient() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE cfg sbx_guard_config; used int;
BEGIN
  SELECT * INTO cfg FROM sbx_guard_config;
  IF cfg IS NULL THEN RAISE EXCEPTION 'sbx-guard: sem configuração'; END IF;
  -- 1) Nenhum outro destinatário entra na fila.
  IF NEW.status IN ('queued', 'sending', 'deferred') AND NEW.contact_id IS DISTINCT FROM cfg.allowed_contact_id THEN
    RAISE EXCEPTION 'sbx-guard: destinatário não autorizado (recipient %)', NEW.id;
  END IF;
  -- 2) No máximo uma tentativa (cobre também o reagendamento de 131049).
  IF NEW.attempts > 1 THEN
    RAISE EXCEPTION 'sbx-guard: segunda tentativa bloqueada (recipient %)', NEW.id;
  END IF;
  -- 3) Autorização de POST (locked_at preenchido): conta e limita no banco inteiro.
  IF NEW.locked_at IS NOT NULL AND (TG_OP = 'INSERT' OR OLD.locked_at IS NULL) THEN
    IF NEW.contact_id IS DISTINCT FROM cfg.allowed_contact_id THEN
      RAISE EXCEPTION 'sbx-guard: autorização para destinatário não autorizado';
    END IF;
    SELECT count(*) INTO used FROM sbx_guard_authorizations;
    IF used >= cfg.max_authorizations THEN
      RAISE EXCEPTION 'sbx-guard: limite de autorizações de POST atingido (% de %)', used, cfg.max_authorizations;
    END IF;
    INSERT INTO sbx_guard_authorizations (recipient_id, contact_id) VALUES (NEW.id, NEW.contact_id);
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER sbx_guard_recipient
BEFORE INSERT OR UPDATE ON campaign_recipients
FOR EACH ROW EXECUTE FUNCTION sbx_guard_recipient();

-- O contato autorizado não pode trocar de telefone durante o teste.
CREATE FUNCTION sbx_guard_contact() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.id = (SELECT allowed_contact_id FROM sbx_guard_config)
     AND OLD.phone_e164 IS NOT NULL AND NEW.phone_e164 IS DISTINCT FROM OLD.phone_e164 THEN
    RAISE EXCEPTION 'sbx-guard: telefone do contato autorizado não pode mudar';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER sbx_guard_contact BEFORE UPDATE ON contacts FOR EACH ROW EXECUTE FUNCTION sbx_guard_contact();

-- A config da trava só muda por superusuário consciente: nada no app escreve nessas tabelas.
COMMIT;
