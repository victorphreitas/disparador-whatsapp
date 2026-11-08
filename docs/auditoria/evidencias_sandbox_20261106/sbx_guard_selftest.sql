-- Autoteste das travas. Tudo dentro de uma transação desfeita no fim (ROLLBACK).
\set ON_ERROR_STOP on
BEGIN;
CREATE TEMP TABLE r (caso text, esperado text, obtido text);

-- T1: outro contato não entra na fila.
DO $$ DECLARE other bigint; BEGIN
  INSERT INTO contacts (phone_e164, opt_in_status) VALUES ('5521900000009', 'unknown') RETURNING id INTO other;
  BEGIN
    UPDATE campaign_recipients SET contact_id = other, status = 'queued' WHERE campaign_id = 1;
    INSERT INTO r VALUES ('T1 outro contato -> queued', 'recusado', 'ACEITO');
  EXCEPTION WHEN raise_exception THEN INSERT INTO r VALUES ('T1 outro contato -> queued', 'recusado', 'recusado: ' || SQLERRM);
  END;
END $$;

-- T2: segunda tentativa (inclui reagendamento de 131049).
DO $$ BEGIN
  BEGIN
    UPDATE campaign_recipients SET attempts = 2 WHERE campaign_id = 1;
    INSERT INTO r VALUES ('T2 attempts=2', 'recusado', 'ACEITO');
  EXCEPTION WHEN raise_exception THEN INSERT INTO r VALUES ('T2 attempts=2', 'recusado', 'recusado: ' || SQLERRM);
  END;
END $$;

-- T3: trava desarmada (max_authorizations=0) impede qualquer autorização de POST.
DO $$ BEGIN
  BEGIN
    UPDATE campaign_recipients SET status = 'sending', attempts = 1, locked_at = now() WHERE campaign_id = 1;
    INSERT INTO r VALUES ('T3 desarmada: locked_at', 'recusado', 'ACEITO');
  EXCEPTION WHEN raise_exception THEN INSERT INTO r VALUES ('T3 desarmada: locked_at', 'recusado', 'recusado: ' || SQLERRM);
  END;
END $$;

-- T4: armada com 1: a primeira autorização passa; a segunda é recusada.
UPDATE sbx_guard_config SET max_authorizations = 1;
DO $$ BEGIN
  BEGIN
    UPDATE campaign_recipients SET status = 'sending', attempts = 1, locked_at = now() WHERE campaign_id = 1;
    INSERT INTO r VALUES ('T4a armada: 1a autorização', 'aceito', 'aceito');
  EXCEPTION WHEN raise_exception THEN INSERT INTO r VALUES ('T4a armada: 1a autorização', 'aceito', 'RECUSADO: ' || SQLERRM);
  END;
  UPDATE campaign_recipients SET locked_at = NULL WHERE campaign_id = 1;
  BEGIN
    UPDATE campaign_recipients SET locked_at = now() WHERE campaign_id = 1;
    INSERT INTO r VALUES ('T4b armada: 2a autorização', 'recusado', 'ACEITO');
  EXCEPTION WHEN raise_exception THEN INSERT INTO r VALUES ('T4b armada: 2a autorização', 'recusado', 'recusado: ' || SQLERRM);
  END;
END $$;

-- T5: telefone do contato autorizado não muda.
DO $$ BEGIN
  BEGIN
    UPDATE contacts SET phone_e164 = '5521900000008' WHERE id = (SELECT allowed_contact_id FROM sbx_guard_config);
    INSERT INTO r VALUES ('T5 trocar telefone do autorizado', 'recusado', 'ACEITO');
  EXCEPTION WHEN raise_exception THEN INSERT INTO r VALUES ('T5 trocar telefone do autorizado', 'recusado', 'recusado: ' || SQLERRM);
  END;
END $$;

SELECT caso, esperado, obtido FROM r;
ROLLBACK;
