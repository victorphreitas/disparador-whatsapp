-- Verificação pós-campanha (wamid sempre mascarado: ele contém o telefone).
select 'guard', (select max_authorizations from sbx_guard_config), (select count(*) from sbx_guard_authorizations);
select 'recipient', id, status, attempts, deferred_count, locked_at is not null, left(wamid,8)||'…' wamid_mask, sent_at is not null, delivered_at is not null, read_at is not null, last_error_code, endpoint_used, pricing_category, billable from campaign_recipients;
select 'msg_out', m.id, m.campaign_recipient_id, m.direction, m.origin, m.type, m.status, m.wamid = cr.wamid as wamid_igual from messages m join campaign_recipients cr on cr.id=m.campaign_recipient_id where m.direction='out';
select 'msg_out_total', count(*) from messages where direction='out';
select 'status_events', w.webhook_event_id, split_part(w.event_key,':',3) st, w.result, w.campaign_recipient_id from wa_events w join campaign_recipients cr on w.wamid=cr.wamid order by w.id;
select 'delivered_keys', count(*) from wa_events w join campaign_recipients cr on w.wamid=cr.wamid where w.event_key like '%:delivered';
select 'raw_ok', bool_and(r.webhook_event_id is not null and encode(sha256(r.body),'hex')=r.sha256), bool_and(e.auth_profile='d360_sandbox'), bool_and(e.quarantined_at is null), bool_and(e.error is null) from webhook_events e left join webhook_raw_bodies r on r.webhook_event_id=e.id where e.id > :baseline;
select 'new_events', count(*), count(*) filter (where processed_at is null) from webhook_events where id > :baseline;
select 'fila', status, count(*) from campaign_recipients group by status;
select 'campaign', status from campaigns where id=1;
