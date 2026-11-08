# 03 — Template de referência: "Base da campanha" (Cluster × Bodytech)

> Fontes: `https://cluster-bodytech-sorteio.vercel.app/admin`, anotações de inspeção autenticada e print da tela logada **que já integravam o pacote de contexto entregue pelo Victor**, datados de 05/11/2026 17:47 e 19:03, página pública `https://cluster-bodytech-sorteio.vercel.app/` e descrição do Excel de referência (ver `04_SPEC_EXCEL_LEADS.md`). **Estas medidas vieram das anotações anexadas; não houve nova medição autenticada na presente auditoria.** O Claude deve validar contra o site de referência em acesso autorizado se for necessário e possível.
> **Senha:** propositalmente ausente deste pacote. Não solicitar segredo em chat, não o exibir, não gravar em prompt, git, screenshot ou logs. Se a inspeção autenticada adicional for indispensável, usar acesso autorizado e mecanismo seguro de entrada local de credenciais.
>
> Na reunião, o Victor diz que o relatório do Pulso "tá nesse templatezinho meio fraco ainda, não tá no teu" (00:18:37). "O teu" = este template do Felipe. É o padrão visual e de fluxo que o Pulso deve seguir.

---

## 1. O que o produto de referência faz

Duas superfícies:

1. **Landing pública de sorteio** (`/`): formulário de inscrição para alunos da Bodytech concorrerem a fones JBL. Gera leads com consentimento.
2. **Painel da equipe** (`/admin`): protegido por **uma senha compartilhada**. A equipe da loja vê quantas pessoas se inscreveram, a evolução por dia, as últimas inscrições, e baixa o Excel com o link de WhatsApp pronto.

O contato com o lead acontece fora do sistema: o vendedor abre o Excel, clica em "Abrir WhatsApp" e manda a mensagem à mão pelo número da loja.

## 2. `/admin` deslogado

- `<title>`: `Cluster — Base da campanha` · `meta robots: noindex,nofollow`
- Header: logo (link para `/`) à esquerda; à direita, em caixa alta com espaçamento largo: `BODYTECH · 31 OUT 2026` (parceiro · data do sorteio).
- Eyebrow: `ACESSO DA EQUIPE`
- H1: `A base da sua campanha.`
- Subtítulo: `Entre para acompanhar as inscrições e baixar o Excel.`
- Campo `Senha de acesso` (password) + botão `Entrar na base →`
- Link `← Voltar ao sorteio`
- Footer: `Cluster · Gadgets e tecnologia no Rio de Janeiro`

## 3. `/admin` logado — layout de cima para baixo

Coluna única centralizada (1160 px com 28 px de margem lateral), muito respiro vertical entre blocos. Tema escuro único, sem alternância claro/escuro.

| # | Bloco | Conteúdo exato e comportamento |
|---|---|---|
| 1 | **Header** | Logo à esquerda · `BODYTECH · 31 OUT 2026` à direita (11–12 px, caixa alta, tracking largo, cor de texto secundária) · linha divisória de 1 px abaixo |
| 2 | **Título** | Eyebrow `CLUSTER × BODYTECH` (oliva, caixa alta, 10 px, tracking largo) · H1 `Inscrições da campanha.` (34 px, peso 700, tracking negativo, **com ponto final**) · botão `Sair` (outline) alinhado à direita |
| 3 | **Card KPI** | Label `INSCRITOS` · número grande em lime (58 px, peso 700) `113` · `Atualizado em 05/11/2026, 17:47:27` · à direita, empilhados: botão primário lime `Baixar Excel com WhatsApp ↗` e botão outline `Atualizar base` |
| 4 | **Card gráfico** | Eyebrow `EVOLUÇÃO DA CAMPANHA` · título `Entradas por dia` · sub `21/10 a 05/11 · horário de Brasília` · à direita KPI `0` em lime + label `INSCRIÇÕES HOJE` · gráfico de barras verticais lime com o valor escrito acima de cada barra (inclusive `0`), grid horizontal sutil, eixo Y 0–40 de 10 em 10, eixo X `dd/mm` com rótulos alternados · disclosure `▸ Ver números por dia` (abre a lista dia → quantidade) |
| 5 | **Últimas inscrições** | Título `Últimas inscrições` + nota à direita `Até 100 registros nesta tela` · tabela: `Nome` · `WhatsApp` (link `Abrir WhatsApp ↗`, lime, sublinhado, abre `wa.me` com a mensagem) · `E-mail` · `Atividade` · `Cadastro` (`dd/mm/aaaa, HH:MM:SS` quebrando em 2 linhas) · ordem: cadastro mais recente primeiro · cabeçalho da tabela com fundo mais claro, linhas com divisória de 1 px |
| 6 | **Nota** | `Status do contato e responsável podem ser preenchidos no Excel baixado. Alterações no arquivo não são sincronizadas com o site.` (texto pequeno, cor secundária) |
| 7 | **Footer** | divisória + `Cluster · Gadgets e tecnologia no Rio de Janeiro` centralizado |

Série do gráfico no print (confere 1:1 com o Excel, total 113):

| 21/10 | 22/10 | 23/10 | 24/10 | 25/10 | 26/10 | 27/10 | 28/10 | 29/10 | 30/10 | 31/10 → 05/11 |
|---|---|---|---|---|---|---|---|---|---|---|
| 9 | 22 | 6 | 40 | 6 | 6 | 16 | 1 | 5 | 2 | 0 em todos |

Regras implícitas:

- O eixo X vai do primeiro dia da campanha até **hoje**, preenchendo dias sem inscrição com 0.
- "Inscrições hoje" conta pela data no fuso **America/Sao_Paulo**, não UTC.
- "Atualizado em" é o momento da última leitura da base; `Atualizar base` refaz a leitura sem recarregar a página.
- A tabela mostra no máximo 100 linhas; o Excel traz todas.
- Detalhe de acabamento: no print, o eixo X pula de `02/11` para `05/11` (o rótulo de 04/11 some). Não copiar esse defeito.

## 4. Tokens visuais e medidas (verificados no navegador)

Valores lidos com `getComputedStyle` na página logada. A página é **HTML/CSS/JS puro** (sem framework): `admin.css`, `admin.js`, `daily-chart.js` (gráfico em SVG) e `whatsapp-message.js` (monta o texto do link `wa.me`).

**Variáveis CSS declaradas:** `--lime: #cafa45` · `--paper: #fbfcf7` · `--ink: #202719` (`paper`/`ink` não aparecem no admin; provavelmente servem à landing clara).

**Fonte:** `Arial, sans-serif` (fonte de sistema, nenhuma webfont carregada).

| Elemento | Medidas |
|---|---|
| Página | fundo `#141611`, texto `#eef2e7`; `main` com `max-width: 1160px` e `padding: 0 28px` (conteúdo útil 1104 px) |
| Header | altura 100 px, `border-bottom: 1px #394031`; texto da direita 11 px, `letter-spacing: 1.4px`, `#b6bfaa` |
| Eyebrow (`CLUSTER × BODYTECH`, `EVOLUÇÃO DA CAMPANHA`) | 10 px, peso 700, `letter-spacing: 1.7px`, `#718151`, caixa alta |
| H1 `Inscrições da campanha.` | 34 px, peso 700, `letter-spacing: -1.6px`, `#eef2e7` |
| Card KPI | fundo `#242b1d`, borda `1px #3b462d`, raio 12 px, `padding: 28px` |
| Label `INSCRITOS` | 10 px, `letter-spacing: 1.6px`, `#b7c7a4` |
| Número do KPI | `<strong>` 58 px, peso 700, `#cafa45` |
| `Atualizado em …` | `<small>` 12 px, `#b7c2ab` |
| Botão primário (`Baixar Excel…`) | fundo `#cafa45`, texto `#243112`, 14 px peso 700, raio 7 px, `padding: 12px 22px`, altura 48 px, largura 246 px |
| Botão secundário (`Atualizar base`, `Sair`) | transparente, texto `#dce4d0`, borda `1px #58634b`, raio 7 px, `padding: 12px 22px`, altura 48 px |
| Card do gráfico | `<section>` fundo `#1b2116`, borda `1px #3b462d`, raio 12 px, `padding: 26px` |
| H2 `Entradas por dia` | 24 px, peso 700, `letter-spacing: -0.6px` |
| Subtítulo `21/10 a 05/11 · horário de Brasília` | 12 px, `#a6b397` |
| Label `INSCRIÇÕES HOJE` | 9 px, `letter-spacing: 1.2px`, `#b7c7a4` |
| Gráfico (SVG) | `viewBox="0 0 900 225"`; barras `rect` com `rx="4"` em `#cafa45` (**só os dias com valor > 0 viram barra**; os dias com 0 mostram só o rótulo); rótulos 12 px `#a6b397`; 5 linhas de grade `1px #35402b` |
| Disclosure `Ver números por dia` | `<details>` com `border-top: 1px #35402b` e `padding-top: 14px`; `summary` 12 px `#b8c99f`; dentro, tabela `Dia` · `Inscrições` (datas `dd/mm/aaaa`, um dia por linha, inclusive os zerados) com 380 px de largura, num contêiner de `max-height: 240px` com rolagem |
| H2 `Últimas inscrições` | 20 px, peso 700; nota `Até 100 registros nesta tela` 11 px `#9ba78c` |
| Contêiner da tabela | fundo `#1e2319`, borda `1px #3c4531`, raio 10 px |
| `th` | 11 px peso 700, `#bdcba9`, fundo `#2b3421`, `padding: 10px 12px`, `border-bottom: 1px #343d2a` |
| `td` | 13 px, `#dce5cf`, `padding: 10px 12px`, `border-bottom: 1px #343d2a` |
| Link `Abrir WhatsApp ↗` | lime, sublinhado, `target` de nova aba com `rel` |
| Nota de rodapé | `<p>` 12 px, `#a6b397` |
| Footer | 11 px, `#8d9980`, `border-top: 1px #343d2a`, `padding: 30px 0 36px` |
| Logo | círculo vermelho `#dc0102` com "CLUSTER" em branco (`cluster-logo.png`), link para `/` com `aria-label="Cluster, início"` |

Tokens sugeridos para o tema "Cluster" no Pulso:

```css
--bg: #141611;          --surface: #1b2116;     --surface-2: #1e2319;
--surface-kpi: #242b1d; --surface-head: #2b3421;
--border: #343d2a;      --border-card: #3b462d; --border-button: #58634b;
--accent: #cafa45;      --on-accent: #243112;
--text: #eef2e7;        --text-cell: #dce5cf;   --text-muted: #a6b397;
--text-label: #b7c7a4;  --eyebrow: #718151;     --footer: #8d9980;
--radius-card: 12px;    --radius-table: 10px;   --radius-button: 7px;
--font: Arial, sans-serif;
```

## 4.1 Contrato de dados do painel (API da referência)

O painel faz uma única leitura, refeita pelo botão `Atualizar base`:

`GET /api/admin?action=leads` (sessão por cookie) responde:

| Campo | Tipo | Observação |
|---|---|---|
| `total` | número | total de inscrições (alimenta o KPI) |
| `latest` | string ISO em UTC | horário da inscrição mais recente |
| `leads` | lista com **no máximo 100** itens `{nome, whatsapp, email, atividade, created_at}` | só os campos da tabela; `created_at` em ISO UTC, convertido para Brasília no navegador; `whatsapp` com 13 dígitos |
| `daily` | lista `{day: "AAAA-MM-DD", count}` | **só os dias que tiveram inscrição** (10 itens); o front preenche os dias vazios até hoje |
| `today` | string `AAAA-MM-DD` | o "hoje" no fuso de Brasília, calculado no servidor |

Comportamentos confirmados:

- `Atualizado em` mostra a hora em que a leitura foi feita no navegador, não a hora da última inscrição.
- A tela de login e o painel estão na mesma página; o JS alterna entre os dois.
- Botões com `id` `logout`, `export` e `refresh`. O endpoint que gera o Excel não foi inspecionado (clicar baixaria o arquivo com dados pessoais).
- Boa prática que vale copiar: a lista da tela recebe **só 5 campos**; CPF, CEP, idade e consentimento ficam fora da resposta e só aparecem no Excel.

## 5. Landing pública (contexto de dados)

- Título: sorteio de fones JBL Soundgear Clips para alunos da Bodytech; retirada na Cluster do Shopping Leblon; ganhador avisado pelo WhatsApp.
- Campos: `Nome completo*`, `WhatsApp*` (prefixo fixo `BR +55`), `E-mail*`, `CPF*` ("uma inscrição por pessoa"), e opcionais em "Um pouco sobre você": `CEP`, `Idade`, `Sexo` (Feminino/Masculino/Outros), `Atividade na Bodytech` (Wolf fit, Step funcional, Yoga, Hyrox, Spinning, Cycle move, Musculação).
- Campo `Website` não obrigatório: quase certamente um **honeypot** anti-bot (escondido do usuário). Vale replicar o padrão em formulários do Pulso.
- Checkbox obrigatório: `Autorizo a Cluster a usar meus dados para organizar os sorteios e me contatar sobre os resultados.` (versão `raffle-v2`).
- Sucesso: `Você está no ritmo!` + data do sorteio + aviso de contato pelo WhatsApp.
- Sem JavaScript: `Ative o JavaScript para preencher o formulário.`
- A meta description cita datas de 24 e 31/10; o corpo da página cita só 31/10. Inconsistência menor, só para registro.

## 6. O que levar para o Pulso e o que não levar

**Levar**

- A hierarquia: um número que importa no topo, a evolução por dia logo abaixo, a lista curta em seguida, e a exportação como ação principal.
- A linguagem curta, em português direto, com títulos terminados em ponto final.
- Datas sempre em horário de Brasília e dito na tela.
- O link "Abrir WhatsApp" com mensagem pronta como **plano B** manual (quando o template não pode ser enviado pela API, por exemplo por falta de opt-in de marketing).
- O tema escuro + lime como tema da marca do cliente Cluster.

**Não levar**

- Senha única compartilhada sem usuário: no Pulso, usar os usuários e papéis que já existem; se o cliente precisar de acesso, criar um papel "cliente leitura" ou link de acesso com expiração.
- A desconexão entre o Excel e o sistema ("alterações no arquivo não são sincronizadas"): o Pulso deve ser a fonte do status e do responsável.
- O e-mail completo na tela sem necessidade: o Pulso já mascara telefone (`5521*****1001`); manter esse padrão de minimização.
