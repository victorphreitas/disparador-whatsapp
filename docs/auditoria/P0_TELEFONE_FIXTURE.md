# P0: telefone de fixture = número real da Cluster

| Campo | Valor |
|---|---|
| Data | 07/11/2026 |
| Estado | **Correção daqui para frente executada em 07/11/2026** (seção 5), autorizada pelo Victor. Histórico do git **não** reescrito; nada commitado. As seções 1 a 4 são a proposta original |
| Método | Comparação interna por SHA-256 da forma canônica (DDI 55 + DDD + 9º dígito). O número não aparece neste documento, em log ou em saída de comando |

## 1. Resultado

- O telefone usado como fixture nos testes e nos exemplos **é a mesma identidade** que o PRD
  (`docs/PRD_Disparador_WhatsApp_Pulso_Cluster.pdf`) chama de "o número da loja": mesmo DDD e mesmos 9 dígitos,
  em todos os formatos (E.164, sem o 9º dígito, com máscara e só os dígitos locais).
  - Não é só coincidência do final 6706. **Tratar como o número real da Cluster.**
- Um dos guias (`Pulso_360dialog_Guia_Completo_Sandbox_Producao_v2.pdf`) o chama de "fictício". Isso está **errado**.
- Outros números do repositório:
  - dois números com final 6706, mas **outros** DDDs (`test_phone.py`): identidades diferentes, mas de origem
    desconhecida;
  - os finais 6707, 6708 e 6709 com o mesmo DDD e o mesmo prefixo (`NewCampaignPage.test.tsx`, 2 commits): são
    vizinhos do número da loja, muito provavelmente de **terceiros reais**.

## 2. Pontos de exposição

| Onde | Ocorrências | Observação |
|---|---|---|
| Arquivos versionados (HEAD) | 20 arquivos | backend: `app/services/phone.py` (docstrings), `README.md`, 6 arquivos de teste. Frontend: `lib/format.ts`, `format.test.ts`, 5 testes de página. Docs: `PROMPTS_CLAUDE_CODE*.md/pdf` (4) e o PRD |
| Arquivos não versionados | 3 | `GUIA_360DIALOG_SANDBOX_PRODUCAO_ATUALIZADO.md`, `PLANO_SANDBOX_CONTROLADO.md`, `Pulso_360dialog_Guia_Completo_Sandbox_Producao_v2.pdf` |
| Histórico do git | 13 dos 46 commits, desde o primeiro (`f2dd836`) | 12 deles já estão no `origin/main` (GitHub, repositório **privado**) |
| Banco de desenvolvimento `disparador` | 1 contato | Os bancos `disparador_test`, `disparador_e2e_tmp` e `disparador_sandbox` têm 0. Só consultas de leitura |
| Fora do repositório | Transcrições locais do Claude Code (12 arquivos) | A memória do Claude já foi corrigida e não contém o número |
| `frontend/dist`, `.pytest_cache` | 0 | — |

## 3. Proposta de substituição (não executada)

Bloco sintético já usado no repositório (`552198765xxxx`). Todos os números foram conferidos como celulares válidos
com o libphonenumber. O Brasil **não tem** faixa oficial de números fictícios, então nenhum número válido é
garantidamente de ninguém. Reusar o bloco já presente não cria uma exposição nova.

| Hoje (mascarado) | Proposto | Formatos a trocar juntos |
|---|---|---|
| Número da loja (final 6706) | `5521987650001` | E.164 `+55…`, só dígitos, sem o 9º dígito (`552187650001`), com máscara `(21) 98765-0001`, local `987650001` |
| Vizinhos 6707, 6708 e 6709 | `5521987650002`, `…0003`, `…0004` | Os mesmos formatos |
| Final 6706 com outro DDD (2 números) | `5511987650001` e `5531987650001` | Conferir com o libphonenumber na implementação |

- O teste do 9º dígito continua válido: a forma antiga de 8 dígitos (`87650001`) começa com 8.
- **Docs em Markdown:** substituir pelo número sintético ou por "final 6706" onde o texto fala da loja.
- **PDFs** (`PROMPTS_CLAUDE_CODE*.pdf`, guia v2): regenerar a partir do Markdown corrigido.
- **PRD:** é o documento do controlador e nomeia o número da loja de propósito. Decisão do Victor:
  - mantê-lo versionado (o número da loja é de contato comercial, mas fica no histórico);
  - ou tirá-lo do git e guardá-lo no cofre.
- **Banco de desenvolvimento:** apagar ou trocar o contato só com autorização. Ele não está em nenhum banco da
  homologação.
- **Guarda contra regressão (teste novo):**
  - percorre os arquivos versionados de texto procurando sequências com forma de telefone BR;
  - recusa qualquer número fora de uma allowlist de blocos sintéticos (`552190000000x`, `552198765xxxx`,
    `55219870001xx`, mais os da tabela acima).
  - **Não** guardar um hash do número real no repositório: um telefone se descobre por força bruta a partir do hash.

## 4. Impacto no histórico do git

| Opção | O que faz | Custo e risco |
|---|---|---|
| **1. Corrigir daqui para frente** (recomendada como mínimo) | Substitui no HEAD e adiciona a guarda | O número continua nos 13 commits antigos, legível para quem tem acesso ao repositório privado |
| **2. Reescrever o histórico** | `git filter-repo --replace-text <mapa>` (o mapa fica **fora** do repositório) e regeneração dos PDFs em todo o histórico | Muda o hash de todos os 46 commits; exige force-push no `origin`; todo clone precisa ser refeito; mensagens e documentos que citam hashes (`DECISOES.md`, relatórios) ficam desatualizados. Os 12 commits locais ainda não enviados entram na reescrita |

- Repositório privado: não há fork público nem visualização em cache pública. O GitHub ainda pode manter objetos
  antigos acessíveis por hash até a coleta de lixo; para um expurgo completo, é preciso pedir ao suporte do GitHub.
- **Recomendação:**
  - opção 1 já, antes do próximo commit;
  - opção 2 só se o controlador (D19) decidir que o número da loja e os vizinhos não podem ficar no histórico,
    **antes** do push dos 12 commits pendentes, para reescrever uma única vez.
- Nada disso é executado sem autorização.

## 5. Correção executada (07/11/2026)

Autorização do Victor: trocar o número da loja e os vizinhos por sintéticos, nos arquivos atuais; **sem** reescrever o
histórico, sem tocar em banco, em `.env` real ou na 360dialog.

### 5.1 Mapeamento aplicado

O bloco proposto na seção 3 (`552198765000x`) **já estava em uso** em `test_single_send.py`. Para não colidir, foi
usado o bloco `98765-410x`, mantendo o DDD de cada número.

| Antes (mascarado) | Depois | Observação |
|---|---|---|
| Número da loja (DDD 21, final 6706) | `5521987654101` | Todos os formatos: E.164, sem o 9º dígito (`552187654101`), `(21) 98765-4101`, local `987654101` e `8765-4101` |
| Vizinhos finais 6707, 6708 e 6709 | `5521987654102`, `…4103`, `…4104` | `NewCampaignPage.test.tsx` |
| Final 6706, DDD 55 | `5555987654101` | `test_phone.py` (normalização de outro DDD) |
| Final 6706, DDD inexistente | mesmo DDD inexistente, assinante `987654101` | `test_phone.py`: continua inválido pelo DDD |
| Máscaras `5521****6706` e `5521*****6706` | final `4101` | Expectativas de teste e exemplos de log |
| PRD (2 menções ao "número da loja") | "oficial da Cluster" (p. 10: "número da loja (oficial da Cluster)"; p. 23: "o número oficial da Cluster") | Sem número e sem os 4 finais: o PRD circula. Trocar por um sintético faria o PRD afirmar um número falso para a loja |

- A forma de 8 dígitos sem o 9º dígito (`8765-4101`) começa com 8: a regra de inserir o 9º dígito continua exercitada.
- As menções "final 6706" em documentos operacionais (checklists de conexão real, homologação) foram mantidas: são a
  referência mascarada ao número real.

### 5.2 PDFs

- `PROMPTS_CLAUDE_CODE_v1.2.pdf`: regenerado com `node docs/tools/build_prompts_pdf.mjs`.
- `PRD_Disparador_WhatsApp_Pulso_Cluster.pdf`, `PROMPTS_CLAUDE_CODE.pdf` e
  `auditoria/Pulso_360dialog_Guia_Completo_Sandbox_Producao_v2.pdf`: sem fonte no repositório; o texto do número foi
  **removido** (redação PyMuPDF, não só coberto) e o substituto escrito no mesmo lugar, com a mesma fonte e cor.
- **PRD original:** continua intacto no commit `HEAD` (`git show HEAD:docs/PRD_Disparador_WhatsApp_Pulso_Cluster.pdf`)
  e em todo o histórico. Proposta, se for preciso guardá-lo fora do git: arquivo cifrado (por exemplo
  `gpg --symmetric --cipher-algo AES256`) num cofre da Pulso com acesso restrito (anexo no gerenciador de senhas da
  empresa), nunca na pasta do projeto nem em nuvem pessoal. Não executado.

### 5.3 Guarda contra regressão

`backend/tests/unit/test_fixture_phones.py` (roda no `make test`):

- percorre os arquivos de texto do repositório (versionados e novos não ignorados) e, com `pdftotext` instalado, os
  PDFs;
- recusa todo telefone BR (DDD válido, com ou sem DDI e 9º dígito) cujo assinante não esteja num bloco sintético
  (`SYNTHETIC_BLOCKS`: repetições como `9999`, `1234`, `8765`, `9876` e os blocos de teste já existentes);
- a mensagem de erro mostra só o DDD e o final; o arquivo não contém número real nem hash.
- Conferido: aplicada ao conteúdo do `HEAD`, a guarda reprova 17 arquivos.
- Limite: um número real que caia por acaso num bloco sintético passa. O Brasil não tem faixa oficial de números
  fictícios, então nenhum número sintético pode ser destinatário de envio real.

### 5.4 O que ainda guarda o número (não alterado)

| Onde | Situação |
|---|---|
| Histórico do git | Os commits antigos e o `origin/main` mantêm o número; reescrita pendente da decisão da Cluster e da Arede (seção 4) |
| Banco de desenvolvimento `disparador` | 1 contato real; não alterado |
| Transcrições locais do Claude Code | As antigas e a desta correção (uma saída de comando mostrou a forma local de 8 dígitos) |
| Caches ignorados pelo git | `backend/.pytest_cache` (ids de teste parametrizados) e `__pycache__`/`.mypy_cache` gerados antes da troca |

### 5.5 Validação final (07/11/2026)

- **Python 3.12:** o upgrade do Ubuntu 24.04 para 26.04 (07/11, 14:46) removeu o pacote `python3.12` às 16:00, e o
  `backend/.venv` ficou sem interpretador. A suíte rodou no Python 3.12.16 da imagem local
  `python:3.12-slim-bookworm` (o mesmo digest do `backend/Dockerfile`), com os pacotes do venv antigo (iguais ao
  `requirements.lock.txt`), em contêiner descartável e com o repositório montado só para leitura. Nada foi baixado.
- **Diff:** toda linha alterada nos arquivos versionados é a linha antiga com o mapeamento aplicado. No código de produção
  (`phone.py`, `format.ts`), só mudaram comentários e docstrings.
- **PDFs:** número ausente no texto extraível, nos metadados (Info e XMP), nas anotações, nos marcadores e nos objetos;
  cada PDF tem uma única revisão (sem atualização incremental) e nenhum objeto órfão.
- **Guarda reforçada:** passou a pegar prefixo de longa distância (`0`, `0xx`, operadora), separador duplo ou com
  barra e o celular local sem DDD com hífen (`9xxxx-xxxx`). Contra o `HEAD`, reprova 17 arquivos (116 ocorrências do
  final 6706 e os 3 vizinhos). Sem falso positivo no repositório atual.
- **Limites medidos da guarda:** escapam número em base64 (os 20 wamid atuais foram decodificados: nenhum carrega
  número real), dígitos separados um a um, número colado a letra ou sublinhado (`tel5521…`, `…_x`), forma local de 9
  dígitos corridos e forma local de 8 dígitos (genéricas demais: dariam falso positivo com anos, versões e IDs), texto
  em imagem (sem OCR) e PDF sem `pdftotext` instalado (o teste de PDF é pulado). Não impede que alguém digite um
  sintético num envio manual: isso continua sendo regra de operação.

### 5.6 Python 3.12 recuperado e revalidação (07/11/2026)

- Runtime CPython 3.12.16 (o mesmo patch da imagem do `backend/Dockerfile`) instalado pelo `uv` 0.13.7 em
  `~/.local/share/pulso-tools/python`, com `--no-bin` (nenhum `python3.12` no PATH). O Python 3.14 do Ubuntu não foi tocado.
- `backend/.venv` recriado com `requirements.lock.txt` (`uv pip install --exact`): `pip freeze` idêntico ao lock, `pip check`
  sem problemas. O venv antigo foi **movido** (não apagado) para
  `../disparador-whatsapp-backups/backend-venv-py312.3-20261107`; para voltar, basta movê-lo de volta.
- `make lint` limpo; `make test` 2007 passaram, 0 falhas e 0 pulados (a guarda varreu repositório e PDFs);
  `make homolog-check` 38/38, sem chamada externa e com o Docker idêntico ao anterior; frontend 873 testes, typecheck
  e lint ok.
