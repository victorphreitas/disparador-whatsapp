# Disparador WhatsApp Pulso / Cluster — Diagramas

> Stack: **Python + FastAPI** (backend e worker), **React + TypeScript** (frontend), **PostgreSQL**, **WhatsApp Cloud API (oficial da Meta) via 360dialog**.
> Gerado a partir da reunião "Alinhamento Pulso / Cluster" de 28/10/2026.

Legenda das fases:

- **Fase 0** — Setup imediato (D0–D2): conta, número, templates.
- **Fase 1 (MVP)** — Disparador massivo e personalizado + webhook de status + funil corrigido.
- **Fase 2** — Inteligência durante a conversa + cockpit do vendedor + retroalimentação do CRM.

---

## 1. Fluxograma ponta a ponta (Fase 0 → Fase 1 → Fase 2)

```mermaid
flowchart LR
    classDef f0 fill:#FFF4E5,stroke:#E8A33D,color:#3D2A00
    classDef f1 fill:#E7F6EE,stroke:#1F8A5B,color:#0B3B26
    classDef f2 fill:#EAF0FF,stroke:#3B5BDB,color:#0F1F5C
    classDef ext fill:#F3F3F3,stroke:#666,color:#222
    classDef err fill:#FDECEC,stroke:#C0392B,color:#5B1111

    subgraph F0["FASE 0 · Setup imediato (D0–D2)"]
        direction TB
        A1["Criar conta 360dialog<br/>+ Meta Business Portfolio"] --> A2{"Número da loja já usa<br/>WhatsApp Business App?"}
        A2 -- "Sim" --> A3["Onboarding com COEXISTÊNCIA<br/>app + API no mesmo número"]
        A2 -- "Não" --> A4["Número novo<br/>dedicado à API"]
        A3 --> A5["Submeter templates por segmento<br/>revisão: minutos até 24h"]
        A4 --> A5
        A5 --> A6["Iniciar Verificação do Negócio<br/>limite sobe de 250 → 2.000 / 24h"]
        A6 --> A7["Script CLI de envio<br/>(campanha urgente)"]
    end

    subgraph F1["FASE 1 · MVP — Disparador massivo personalizado"]
        direction TB
        B1[("Base do cliente<br/>Postgres do Arede")] --> B2["Segmentação + mensagem<br/>por contato (SQL / CSV)"]
        B2 --> B3["React: importar lista e<br/>mapear colunas → variáveis"]
        B3 --> B4["FastAPI valida: opt-in, supressão,<br/>template APROVADO, variáveis"]
        B4 --> B5["Preview por contato<br/>+ estimativa de custo (R$)"]
        B5 --> B6{"Aprovar<br/>campanha?"}
        B6 -. "Não: ajustar" .-> B3
        B6 -- "Sim" --> B7[("Fila send_jobs<br/>Postgres · SKIP LOCKED")]
        B7 --> B8["Worker Python<br/>rate limit · retries · idempotência"]
        B8 --> B9[["WhatsApp Cloud API<br/>via 360dialog"]]
        B9 --> B10(["Cliente recebe no WhatsApp"])
        B10 -. "status + respostas" .-> B11["POST /webhooks/whatsapp<br/>grava evento bruto + ACK 200"]
        B11 --> B12[("messages / conversations<br/>sent · delivered · read · failed")]
        B12 --> B13{"Falhou?"}
        B13 -- "131049 limite<br/>de marketing" --> B14["Reagendar ≥ 24h"]
        B13 -- "131026 não<br/>entregável" --> B15["Suprimir contato"]
        B13 -- "Não" --> B16["Dashboard: funil sobre ENTREGUES<br/>custo por resposta · interesse · venda"]
        B16 --> B17["Inbox + marcação manual<br/>Interesse · Rejeição · Venda · Opt-out"]
    end

    subgraph F2["FASE 2 · Inteligência durante a conversa"]
        direction TB
        C1["Mensagens recebidas<br/>+ ecos do app do vendedor"] --> C2["Classificação com LLM<br/>intenção · objeção · produto · sentimento"]
        C2 --> C3["Mapa de KPIs do Arede<br/>score da conversa e do vendedor"]
        C3 --> C4["Próxima melhor ação<br/>quem · o quê · com qual script"]
        C4 --> C5["Cockpit do Vendedor (web)"]
        C5 --> C6["Botão wa.me → abre o<br/>WhatsApp Business App"]
        C6 --> C7["Vendedor conversa no app<br/>(coexistência)"]
        C7 -. "webhook<br/>smb_message_echoes" .-> C1
        C7 --> C8[("Venda atribuída +<br/>retroalimenta a Base do Arede<br/>→ nova segmentação (Fase 1)")]
    end

    F0 == "templates aprovados<br/>+ número conectado" ==> F1
    F1 == "todas as mensagens<br/>no nosso banco" ==> F2

    class A1,A2,A3,A4,A5,A6,A7 f0
    class B1,B2,B3,B4,B5,B6,B7,B8,B11,B12,B13,B16,B17 f1
    class B14,B15 err
    class B9,B10 ext
    class C1,C2,C3,C4,C5,C6,C7,C8 f2
```

---

## 2. Arquitetura de componentes

```mermaid
flowchart LR
    classDef fe fill:#EAF0FF,stroke:#3B5BDB,color:#0F1F5C
    classDef be fill:#E7F6EE,stroke:#1F8A5B,color:#0B3B26
    classDef db fill:#FFF4E5,stroke:#E8A33D,color:#3D2A00
    classDef ext fill:#F3F3F3,stroke:#666,color:#222
    classDef p2 fill:#F4EAFE,stroke:#7B3FC4,color:#2E0F52

    subgraph USR["Usuários"]
        U1["Analista / Gestor<br/>(Arede, Roberto)"]
        U2["Vendedor da loja<br/>(celular)"]
    end

    FE["Frontend React + TypeScript (Vite)<br/>Campanhas · Templates · Funil · Inbox · Cockpit do Vendedor (F2)"]

    subgraph SRV["Servidor — máquina do Victor (Docker Compose) → VPS"]
        API["FastAPI · API REST<br/>/campaigns /templates<br/>/contacts /reports"]
        DB[("PostgreSQL 16<br/>contatos · campanhas · mensagens<br/>fila send_jobs · eventos brutos")]
        WK["Worker de envio<br/>asyncio + httpx<br/>rate limit · retries"]
        WH["FastAPI · /webhooks/whatsapp<br/>ACK 200 imediato"]
        PR["Processador de eventos<br/>status · inbound · echoes"]
        AI["Serviço de IA (F2)<br/>classificação + próxima ação"]
        API --> DB
        WK <--> DB
        WH --> DB
        PR <--> DB
        AI <--> DB
    end

    subgraph EXT["Externos"]
        ARE[("Base / CRM do Arede")]
        TUN["Cloudflare Tunnel / Caddy<br/>HTTPS público"]
        D360["360dialog<br/>BSP sem markup"]
        META["Meta<br/>WhatsApp Cloud API"]
        LLM["LLM<br/>(API ou local)"]
    end

    U1 --> FE
    U2 --> FE
    FE -- "REST + JWT" --> API
    ARE -- "SQL view / CSV" --> API
    WK -- "POST /messages" --> D360
    D360 <--> META
    D360 -- "webhooks" --> TUN
    TUN --> WH
    AI -.-> LLM

    class FE fe
    class API,WH,WK,PR be
    class DB,ARE db
    class D360,META,TUN,LLM,U1,U2 ext
    class AI p2
```

---

## 3. Sequência: disparo de uma campanha e retorno de status

```mermaid
sequenceDiagram
    autonumber
    actor A as Analista (Arede)
    participant FE as React
    participant API as FastAPI
    participant DB as PostgreSQL
    participant WK as Worker
    participant BSP as 360dialog / Cloud API
    participant C as Cliente
    participant WH as /webhooks/whatsapp

    A->>FE: Sobe lista segmentada (contato + template + variáveis)
    FE->>API: POST /campaigns/{id}/recipients
    API->>DB: valida opt-in, supressão, template APROVADO
    API-->>FE: preview + custo estimado
    A->>FE: Aprova e agenda
    FE->>API: POST /campaigns/{id}/start
    API->>DB: cria send_jobs (status=queued)
    loop até esvaziar a fila (respeitando limites)
        WK->>DB: SELECT ... FOR UPDATE SKIP LOCKED
        WK->>BSP: POST /messages (template + parâmetros)
        BSP-->>WK: 200 + wamid
        WK->>DB: recipient.status = sent, grava wamid
    end
    BSP->>C: entrega a mensagem
    BSP->>WH: status delivered / read / failed
    WH->>DB: grava evento bruto (idempotente)
    WH-->>BSP: 200 OK imediato
    C->>BSP: responde "quero as fotos!"
    BSP->>WH: mensagem recebida (abre janela de 24h)
    WH->>DB: messages(direction=in) + atualiza funil
    A->>FE: marca Interesse / Venda (F1) ou IA classifica (F2)
```

---

## 4. Ciclo de vida de uma mensagem

```mermaid
stateDiagram-v2
    [*] --> queued: campanha iniciada
    queued --> sending: worker pega o job
    sending --> sent: API aceitou (wamid)
    sending --> queued: 130429 / erro 5xx (backoff)
    sending --> failed: erro definitivo (template, parâmetro)
    sent --> delivered: webhook delivered (cobrado)
    sent --> failed: webhook failed
    delivered --> read: webhook read (só se o cliente tiver confirmação de leitura ativa)
    delivered --> replied: cliente respondeu
    read --> replied: cliente respondeu
    failed --> deferred: 131049 (limite de marketing por usuário)
    deferred --> queued: após ≥ 24h
    failed --> suppressed: 131026 / opt-out
    replied --> [*]
    suppressed --> [*]
```

---

## 5. Roadmap de construção

```mermaid
gantt
    title Roadmap — Disparador WhatsApp Pulso / Cluster
    dateFormat  YYYY-MM-DD
    axisFormat  %d/%m
    excludes    weekends

    section Fase 0 · Setup
    Conta 360dialog + número (coexistência)     :f0a, 2026-10-29, 1d
    Templates + script CLI de envio             :f0b, 2026-10-29, 2d
    Verificação do negócio (Meta)               :f0c, 2026-10-29, 5d

    section Fase 1 · MVP
    Backend core (modelos, fila, worker)        :f1a, 2026-11-02, 4d
    Webhook + processador de status             :f1b, after f1a, 2d
    Frontend (campanhas, templates, preview)    :f1c, 2026-11-04, 5d
    Funil corrigido + inbox + marcação          :f1d, after f1b, 3d
    Deploy VPS + backup + monitoramento         :f1e, after f1d, 2d

    section Fase 2 · Inteligência
    Ingestão de ecos + histórico (coexistência) :f2a, after f1e, 4d
    Classificação LLM + mapa de KPIs            :f2b, after f2a, 8d
    Cockpit do vendedor + próxima ação          :f2c, after f2a, 10d
    Atribuição de venda + retro CRM             :f2d, after f2c, 5d

    section Fase 3 · Produto
    Multi-tenant + Tech Provider próprio        :f3a, after f2d, 20d
```
