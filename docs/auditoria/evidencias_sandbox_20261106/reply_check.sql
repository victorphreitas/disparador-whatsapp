-- Verificação da resposta citada / opt-out. Sem conteúdo, sem telefone, wamid mascarado.
-- Uso: psql -v baseline=<maior id antes>
select 'novos_eventos', e.id, e.received_at::time(0), e.auth_profile, e.processed_at is not null, e.quarantined_at is null, e.error is null,
       (r.webhook_event_id is not null and encode(sha256(r.body),'hex')=r.sha256) raw_ok
  from webhook_events e left join webhook_raw_bodies r on r.webhook_event_id=e.id where e.id > :baseline order by e.id;
select 'wa_events', w.webhook_event_id, w.kind, w.result, w.detail, w.campaign_recipient_id from wa_events w where w.webhook_event_id > :baseline order by w.id;
select 'msg_in', m.id, m.type, m.correlation, m.needs_review, m.review_reason, m.campaign_recipient_id, m.candidate_recipient_id,
       m.context_wamid is not null as tem_context,
       m.context_wamid = (select wamid from campaign_recipients where id=1) as context_eh_campanha,
       upper(trim(m.body)) in ('SAIR','PARAR','STOP','CANCELAR','DESCADASTRAR') as eh_palavra_optout
  from messages m where m.direction='in' and m.wa_event_id in (select id from wa_events where webhook_event_id > :baseline) order by m.id;
select 'context_no_payload', e.id, jsonb_path_exists(e.payload,'$.entry[0].changes[0].value.messages[0].context.id') from webhook_events e where e.id > :baseline order by e.id;
select 'recipient', status, replied_at is not null, outcome, outcome_at is not null, delivery_inferred, sent_at is not null, delivered_at, read_at is not null, attempts from campaign_recipients where id=1;
select 'outcomes', type, source, count(*) from outcomes group by 2,3;
select 'contato', opt_in_status, opted_out_at is not null from contacts;
select 'supressoes', reason, source, count(*) from suppressions group by 2,3;
select 'audit_optout', count(*) from audit_logs where action='contact.opt_out';
select 'msgs', direction, count(*) from messages group by 2 order by 2;
select 'guard', max_authorizations, (select count(*) from sbx_guard_authorizations) from sbx_guard_config;
select 'fila', status, count(*) from campaign_recipients group by 2;
