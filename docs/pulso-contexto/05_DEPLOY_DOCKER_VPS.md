# 05 — Hospedagem do Pulso: comparação oficial e proposta Docker

**Pesquisa atualizada em 05/11/2026.** Esta é uma análise para decidir; nenhuma VPS foi contratada, nenhum deploy foi realizado. O Felipe pediu custo baixo, operação 24/7 e, preferencialmente, servidor em São Paulo (`01_TRANSCRICAO_REUNIAO.md`, ~00:25:59). Hetzner foi uma sugestão de pesquisa, **não** uma escolha já aprovada.

## Decisão executiva

**Primeira opção a validar: Magalu Cloud, região Sudeste (SE1)** — referência oficial **2 vCPU, 4 GB RAM, 40 GB, R$ 102,99 por 730 h** (preço informativo de 02/10/2026 com impostos incluídos). Oferece cobrança em reais, localização nacional e Linux para Docker Compose. **A aprovação depende de checar disponibilidade da região, IP público, tarifas de tráfego, backups, snapshot, desempenho real, suporte e total da fatura.**

**Segunda opção: Akamai/Linode São Paulo**, 2 vCPU/4 GB/80 GB, **US$ 33,60/mês** na tabela regional oficial. É mais caro que a Magalu na referência básica, mas com oferta de recursos e documentação conhecida. **Terceira: Vultr São Paulo**; tem região local e Docker, mas o preço **de São Paulo** deve ser consultado no checkout (a tabela global de aproximadamente US$ 20 não comprova preço regional). Comparar preço *efetivo* incluindo dólar, impostos, backup e tráfego antes de escolher.

**Hetzner:** seus datacenters Cloud documentados ficam fora do Brasil (Alemanha, Finlândia, EUA, Singapura); portanto não atende à preferência explícita por São Paulo. É tecnicamente viável para Docker, mas só considerar com aceitação de latência, residência de dados e valor regional confirmado.

| Provedor/região | Referência comparável | Preço público conferido | Pendências antes de contratar |
|---|---|---|---|
| Magalu Cloud — Sudeste SE1 | Balanced Value, 2 vCPU, 4 GB, 40 GB | **R$ 102,99 / 730 h** | IP público, tráfego, estoque, snapshot, backup externo, suporte |
| Akamai/Linode — São Paulo | Shared CPU, 2 vCPU, 4 GB, 80 GB | **US$ 33,60/mês** | impostos, câmbio, backup e cobrança final |
| Vultr — São Paulo | Cloud Compute Regular, 2 vCPU, 4 GB (a confirmar) | **preço regional não validado** | cotar região São Paulo no checkout; comparar todos os extras |
| Hetzner Cloud — exterior | 4 GB (plano exato a escolher) | **não usado como base de cotação BR** | sem datacenter no Brasil; checar custo, jurisdição e latência |

### Fontes primárias

1. [Magalu Cloud — tabela oficial (vigência 02/10/2026)](https://docs.magalu.cloud/docs/finops/bss/price/price-list). Identificador da referência 2/4/40 SE1: `BR4100000100GB1CC0040`; os preços são informativos e podem mudar no checkout.
2. [Akamai — preços específicos São Paulo](https://www.akamai.com/cloud/pricing/sao-paulo), linha `Linode 4 GB`.
3. [Vultr — Cloud Compute](https://docs.vultr.com/product-overviews/cloud-compute) e [política oficial de diferença de preço por região](https://docs.vultr.com/support/platform/billing/is-pricing-the-same-in-all-data-center-locations).
4. [Hetzner — regiões Cloud](https://docs.hetzner.com/cloud/general/locations/).

**Não assumir preços promocionais de contrato plurianual como mensalidade recorrente**, nem valores de região EUA como se fossem São Paulo. Não foi possível confirmar, em fontes primárias suficientes, uma cotação completa para Hostinger, Oracle Free e Fly.io equivalente ao cenário Docker Compose + Postgres; se o Claude encontrar ofertas, deve adicioná-las com preço oficial, localização, condições de renovação e custo total. Preferir simplicidade operacional sobre economia de poucos reais.

## Arquitetura-alvo mínima e segura

```mermaid
flowchart TD
    internet["Internet / WhatsApp webhooks"] --> tls["Caddy: HTTPS / rate limits"]
    tls --> frontend["React compilado, estático"]
    tls --> api["FastAPI"]
    api --> postgres["Postgres privado, volume persistente"]
    worker["Worker + retry + idempotência"] --> postgres
    api --> outbox["Provedor 360dialog: somente após liberação"]
    worker --> outbox
    postgres --> backup["pg_dump criptografado / storage fora da VPS"]
```

Componentes esperados em `docker-compose.prod.yml`: `caddy`, `frontend` (ou assets estáticos no Caddy), `api`, `worker`, `postgres`, e serviço/script de backup. **Não** expor Postgres ou ferramentas de administração à internet. Nenhuma chave real no Git. Definir limite de recursos, logs com rotação, healthchecks, dependências de subida e migrações Alembic seguras (etapa de release **única**, com backup antes). Não iniciar novos disparos antes de confirmar o banco, a configuração do worker e a fila em produção.

## Operação e recuperação: critérios de aceite

- [ ] A VPS tem de fato IP público alcançável por webhook HTTPS, domínio, certificado válido e `X-Forwarded-*`/origens controladas.
- [ ] Firewall: apenas `80/443` públicos; SSH restrito por chave e origem quando possível. PostgreSQL na rede privada do Compose.
- [ ] Segredos com permissão restrita, fora do repositório; um fluxo conhecido de rotação de chaves. Logs nunca exibem token, password, CPF ou payload integral com PII.
- [ ] Backup **fora da mesma VPS**, com retenção apropriada e teste real de restauração em banco separado documentado. Snapshot complementar, não substituto do backup do banco.
- [ ] `restart` e healthchecks para serviços, **mais monitor externo** e alerta por indisponibilidade, falhas de webhook, fila parada, disco e falha de backup.
- [ ] Worker reinicia sem duplicar envios: testar travas, idempotência, lease/stale rows, reconciliar mensagens em estado `sending`/`unknown` antes de retentar.
- [ ] Deploy versionado e rollback documentado; estratégias de migração reversível ou compatível, nunca downgrade destrutivo automático.
- [ ] Política de retenção de eventos crus, controle de acesso e exportações auditadas, backups protegidos, e análise de LGPD com responsável pela base.
- [ ] Testar volume sintético, reinício do worker, ausência temporária da 360dialog, indisponibilidade do banco e restauração no **ambiente isolado** antes de liberar produção.

## Passos propostos (NÃO executar no estágio de auditoria)

1. Confirmar via orçamento/checkout 2 ou 3 opções regionais (São Paulo) e estimar custo completo por 12 meses. Registrar em `docs/auditoria/DECISOES.md` a opção escolhida e por quê.
2. Criar Dockerfiles e Compose de produção com **mock ativo no ambiente de testes**, SSL, migrações one-shot, healthchecks, log rotation, backup e monitoria.
3. Provisionar VPS somente após autorização explícita do Victor. Aplicar menor privilégio, domínio, DNS, TLS, firewall e armazenamento persistente.
4. Executar e documentar teste de restauração, worker idempotente, webhooks e fluxos sintéticos em homologação isolada.
5. Conectar WABA/360dialog real e habilitar envio real somente com autorização **separada**, consentimentos e suporte da 360dialog (ver `06` e `07`).

> Estimativa de CPU/RAM é preliminar: 2 vCPU/4 GB é **ponto de partida**, não garantia de capacidade; o Claude deve dimensionar pelo repositório, número de jobs, concorrência, picos de webhook, RAM e retenção de histórico/ mídia.
