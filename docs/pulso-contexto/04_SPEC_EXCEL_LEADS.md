# 04 — Especificação do Excel de leads (modelo "definitivo")

> Fonte: `Cluster-Bodytech-Leads-2026-11-05.xlsx`, baixado do `/admin` de referência em 05/11/2026.
> Na reunião, o Felipe pediu para tratar este arquivo **como a versão final do modelo**: as próximas campanhas vão usar o mesmo formato (ver `01_TRANSCRICAO_REUNIAO.md`, 00:08:45 e 00:10:05).
>
> **Privacidade:** o arquivo real tem nome, telefone, e-mail, CPF, CEP, sexo e idade de 113 pessoas. Nada disso foi copiado para cá. Os exemplos abaixo são fictícios. **Não comite o .xlsx real no repositório.** Para testes, gere um arquivo sintético com o mesmo esquema (há um gerador sugerido no fim).

---

## 1. Estrutura do arquivo

| Item | Valor observado |
|---|---|
| Nome do arquivo | `Cluster-Bodytech-Leads-AAAA-MM-DD.xlsx` (data do download) |
| Abas | 1 aba, chamada `Leads` |
| Linhas | 1 linha de cabeçalho + 1 linha por inscrição (113 no arquivo de referência) |
| Colunas | 20 (A até T) |
| Autofiltro | ligado em `A1:T{última linha}` |
| Painéis congelados | nenhum |
| Estilo do cabeçalho | sem negrito nem preenchimento (Calibri 12, padrão) |
| Validação de dados | nenhuma (Status e Responsável são texto livre) |
| Gerado por | `openpyxl` (metadado `creator`) |

## 2. Colunas (ordem e nomes exatos)

| Col | Cabeçalho exato | Tipo / formato da célula | Regra / origem | Exemplo fictício |
|---|---|---|---|---|
| A | `Nome` | texto | como digitado no formulário (há nomes em CAIXA ALTA e em minúsculas) | `Joana Exemplo Silva` |
| B | `WhatsApp internacional` | **texto** (formato `@`) | só dígitos, `55` + DDD + número; 13 dígitos em todas as linhas | `5521999990001` |
| C | `Abrir WhatsApp` | texto fixo `Abrir WhatsApp` **com hyperlink** | `https://wa.me/{col B}?text={mensagem URL-encoded}` | ver seção 3 |
| D | `E-mail` | texto | como digitado | `joana@exemplo.com` |
| E | `Atividade` | texto | lista do formulário: Wolf fit, Step funcional, Yoga, Hyrox, Spinning, Cycle move, Musculação; pode vir vazia | `Wolf fit` |
| F | `Status do contato` | texto | sempre `Não contatado` na exportação; a equipe edita no Excel | `Não contatado` |
| G | `Responsável` | texto | sempre vazio na exportação; a equipe edita no Excel | *(vazio)* |
| H | `Data do cadastro (Brasília)` | **texto** (não é data do Excel) | `dd/mm/aaaa, HH:MM:SS` no fuso America/Sao_Paulo | `21/10/2026, 20:54:29` |
| I | `CPF` | **texto** (`@`) | 11 dígitos, sem máscara, preserva zero à esquerda | `00000000191` |
| J | `CEP` | **texto** (`@`) | 8 dígitos, sem máscara; pode vir vazio | `22410000` |
| K | `Sexo` | texto | Feminino / Masculino / Outros; pode vir vazio | `Feminino` |
| L | `Idade` | **número** inteiro | pode vir vazio | `42` |
| M | `Origem` | texto | slug do parceiro | `bodytech` |
| N | `Campanha` | texto | slug da campanha | `cluster-bodytech-2026-10-24` |
| O | `Consentimento sorteio` | texto | `Sim` (obrigatório no formulário) | `Sim` |
| P | `Autorização marketing` | texto | `Não coletada` em **todas** as linhas da referência | `Não coletada` |
| Q | `Versão do consentimento` | texto | versão do texto aceito | `raffle-v2` |
| R | `Texto autorizado` | texto | texto literal que a pessoa aceitou | `Autorizo a Cluster a usar meus dados para organizar os sorteios e me contatar sobre os resultados.` |
| S | `Data do sorteio` | texto | datas dos sorteios da campanha | `24/10/2026 e 31/10/2026` |
| T | `Protocolo` | **texto** (`@`) | UUID v4 da inscrição (chave única) | `3f2c…-…` |

Larguras de coluna usadas (unidades do Excel), para replicar a aparência:
A 28.8 · B 24.8 · C 22.8 · D 32.8 · E 18.8 · F 20.8 · G 22.8 · H 28.8 · I 18.8 · J 14.8 · K 14.8 · L 10.8 · M 14.8 · N 34.8 · O 23.8 · P 23.8 · Q 24.8 · R 65.8 · S 20.8 · T 40.8

## 3. Mensagem pré-preenchida do link "Abrir WhatsApp"

Todas as 113 linhas usam o mesmo texto, trocando só o primeiro nome. Decodificado:

```text
Olá, {primeiro_nome}! Aqui é da Cluster do Shopping Leblon. Temos um benefício exclusivo para alunos da Bodytech:

Na compra de qualquer Fone JBL Bluetooth, leva um fone Hrebos grátis.

Quer ajuda para escolher o seu?
```

- `{primeiro_nome}` = primeira palavra da coluna `Nome`, **sem normalizar caixa** (um nome cadastrado em CAIXA ALTA vira "Olá, JOANA!"). No Pulso, normalizar para "Ana" é uma melhoria barata.
- Quebras de linha viram `%0A`; o texto inteiro passa por URL-encoding (UTF-8).
- O link **não envia nada**: abre o WhatsApp do vendedor com o texto pronto. É envio manual, 1 a 1, pelo número da loja.

## 4. O que este arquivo diz sobre o processo (leitura para a auditoria)

1. **O trabalho do vendedor acontece fora do sistema.** Status e responsável são preenchidos à mão no Excel, e a própria tela avisa que "alterações no arquivo não são sincronizadas com o site". Isso é exatamente o espaço que o Pulso ocupa: fila por vendedor, status atualizado pelo webhook e pelas respostas, funil.
2. **Consentimento:** a base tem consentimento para *sorteio e contato sobre o resultado* (`Consentimento sorteio = Sim`), mas **`Autorização marketing = Não coletada` em 100% das linhas**. A mensagem do link, porém, é uma oferta comercial.
   - Se o Pulso importar esta base para um disparo via API com template de **marketing**, a regra de opt-in que o Pulso já aplica vai (corretamente) bloquear todas as linhas.
   - Isso não é bug a ser contornado: é uma decisão de negócio/jurídica (coletar opt-in de marketing futuro, ou usar comunicação estritamente pertinente ao resultado do sorteio quando autorizada e classificada corretamente). Registrar como **decisão aberta** para o Victor e o responsável pela campanha; o Claude Code não deve "resolver" afrouxando a validação, nem assumir que um envio manual `wa.me` isenta a equipe de respeitar o consentimento.
3. **Chave única:** `Protocolo` (UUID). Há 2 telefones e 2 e-mails repetidos entre 113 linhas, então telefone não serve como chave de inscrição, só como chave de contato (dedupe no cadastro global do Pulso).
4. **Datas como texto:** a coluna H é string, não data do Excel. Ordenar por ela no Excel funciona mal (ordem alfabética). Manter o formato exato por compatibilidade e, se for desejado, adicionar ordenação correta só na tela.

## 5. Mapeamento para a importação do Pulso (proposta)

O wizard "Nova campanha" do Pulso hoje aceita **CSV** e pede para mapear colunas (telefone, nome, opt-in + atributos). Para o modelo virar padrão:

| Coluna do Excel | Campo no Pulso | Observação |
|---|---|---|
| `WhatsApp internacional` | telefone (E.164 sem `+`) | já vem no formato certo |
| `Nome` | nome | derivar `primeiro_nome` com caixa normalizada |
| `Autorização marketing` | opt-in | `Sim` → opt-in; `Não` → negativa; `Não coletada`/vazio → "sem informação" (bloqueia em template de marketing) |
| `Atividade`, `Origem`, `Campanha`, `Sexo`, `Idade`, `CEP` | atributos do contato | úteis para segmentação e variáveis de template |
| `Consentimento sorteio`, `Versão do consentimento`, `Texto autorizado` | trilha de consentimento | guardar como evidência (LGPD), não como opt-in de marketing |
| `Protocolo` | id externo da inscrição | idempotência na reimportação |
| `Status do contato`, `Responsável` | status e dono do contato | o Pulso passa a **escrever** essas colunas na exportação |
| `CPF` | não importar por padrão | o disparo não precisa de CPF; importar só se houver finalidade definida (minimização de dados) |
| `Abrir WhatsApp` | ignorar na importação | o Pulso regenera na exportação |

Requisitos que saem disso:

- Aceitar **.xlsx** além de CSV no upload (hoje a tela diz "Escolha ou arraste um arquivo CSV").
- **Auto-mapeamento** quando o cabeçalho bater com este modelo (sem o usuário escolher coluna por coluna). O mapeamento manual continua para outros arquivos.
- Preservar zeros à esquerda (ler B, I, J, T como texto).
- **Exportação no mesmo modelo**, com F e G preenchidos pelo Pulso (status real do funil e vendedor responsável), e com colunas extras opcionais **no fim** (ex.: `Status de entrega`, `Última resposta`, `Botão clicado`), sem mudar a ordem das 20 originais.
- **Segurança na exportação:** proteger links, limitar por papel/permissão, auditar download e neutralizar *formula injection* em valores importados que iniciem com `=`, `+`, `-`, `@` ou caracteres de controle. A coluna de link `Abrir WhatsApp` é exceção gerada pelo servidor, nunca fórmula montada diretamente de conteúdo não confiável.
- O importador não deve exigir que **todas as 20 colunas** sejam persistidas no banco: respeitar minimização (sobretudo CPF, CEP, sexo e idade). Desenhar uma estratégia explícita para exportação fiel quando dados sensíveis não forem retidos, com transparência sobre limites e autorização antes de decidir armazená-los.

## 6. Gerador de arquivo sintético para testes (sugestão)

Peça ao Claude Code para criar `backend/tests/fixtures/make_leads_xlsx.py` que gere N linhas fictícias com exatamente as 20 colunas acima, os mesmos formatos de célula (texto em B, I, J, T; número em L), hyperlink na coluna C e autofiltro. Usar telefones da faixa de teste do próprio Pulso (`55219912010xx`) e CPFs inválidos de propósito. Esse arquivo vira o fixture dos testes de importação/exportação.
