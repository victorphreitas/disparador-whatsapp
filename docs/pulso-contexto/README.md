# Pacote de contexto — Pulso × template Cluster

Material para o Claude Code auditar o Pulso e montar a rota até o template de referência do Felipe, a partir da reunião de 05/11/2026.

## Como usar

1. Copie esta pasta para `docs/pulso-contexto/` no repositório `disparador-whatsapp`.
2. Abra o Claude Code na raiz do repositório e cole o bloco do arquivo `00_PROMPT_MESTRE.md`.
3. O Claude Code deve **auditar sem mexer no produto** (pode escrever relatórios na pasta `docs/auditoria/`), parar e apresentar evidências. Só então, depois de aprovação do Victor, produzir a rota técnica por marcos. **Implementação somente após a segunda aprovação**. Deploy e envio real ainda precisam de aprovações separadas.

**Não coloque no repositório:** o vídeo da reunião, o Excel real de leads e a senha do admin de referência. Os três têm dados pessoais ou credenciais.
Também ficam fora (já no `.gitignore`): as transcrições `01`/`01b` e o diagnóstico original `02_DIAGNOSTICO_DO_VIDEO.md`.

## Arquivos

| Arquivo | Para que serve |
|---|---|
| `00_PROMPT_MESTRE.md` | O prompt para colar: papel, contexto, regras, as 4 fases com portões, marcos M0–M5 e a definição de pronto do MVP |
| `01_TRANSCRICAO_REUNIAO.md` | Transcrição revisada da reunião (material de origem). **Local e confidencial, fora do repositório** (`.gitignore`) |
| `01b_TRANSCRICAO_BRUTA.md` | Transcrição automática da reunião, para conferência. **Local e confidencial, fora do repositório** (`.gitignore`) |
| `02_DIAGNOSTICO_TECNICO.md` | Versão sanitizada e versionada do diagnóstico: o que o Pulso já tem, bugs B1–B7, requisitos MVP-01 a MVP-11 com rastreabilidade, fatos oficiais × hipóteses, decisões iniciais D1–D7 (ampliadas em `07`). O original com falas e nomes (`02_DIAGNOSTICO_DO_VIDEO.md`) fica só local |
| `03_TEMPLATE_REFERENCIA_ADMIN.md` | O template de referência: layout, textos exatos, tokens de cor medidos, comportamento, o que levar e o que não levar |
| `04_SPEC_EXCEL_LEADS.md` | O modelo Excel definitivo: 20 colunas, formatos, link `wa.me` com a mensagem, mapeamento para a importação, alerta de consentimento |
| `05_DEPLOY_DOCKER_VPS.md` | Comparação baseada em **fontes oficiais**: Magalu SE1, Akamai São Paulo, Vultr regional e Hetzner, arquitetura Docker/backup/monitoria |
| `06_RUNBOOK_JANELA_24H.md` | Runbook **condicional** de coexistência: cliente direto × parceiro; checkpoint de 24h **não comprovado** para este contrato |
| `07_DECISOES_E_EVIDENCIAS.md` | Evidências com grau de certeza, links oficiais, decisões D1–D9, proposta de rota aditiva e testes sintéticos |

## Os três pontos que mais mudam o plano

1. **A base da Bodytech não tem autorização de marketing** (`Não coletada` em 100% das linhas). Disparar oferta pela API para essa base vai ser bloqueado pela validação do próprio Pulso, e deve ser. Decisão D2.
2. **A Hetzner não tem datacenter Cloud no Brasil.** Para "São Paulo de preferência", a referência inicial mais interessante foi a **Magalu SE1, 2vCPU/4GB/40GB por R$102,99/730h** na tabela oficial; comparar com Akamai/Linode SP (**US$33,60/mês**) e cotar Vultr SP.
3. **A janela de 24 h do histórico é hipótese da reunião, não requisito oficial confirmado da conta direta 360dialog.** Para parceiros, `history` pode chegar ao webhook do parceiro; para **clientes diretos**, a 360dialog documenta sincronização e download via Hub, às vezes dependentes de **suporte pré-onboarding**. Conectar número real só depois de confirmar esse caminho e preparar a persistência.

## Limites de confiabilidade deste pacote

- O vídeo original é uma gravação de 34min44s; o ZIP enviado já continha duas versões da transcrição. Elas foram preservadas **como material de origem**, sem declarar uma nova transcrição verbatim independente. Trechos `[?]` devem ser conferidos com o áudio quando influenciarem uma decisão.
- As medidas da área logada do template vêm de anotações de uma inspeção prévia incluídas no pacote de origem. A URL pública de login foi conferida; o painel autenticado não foi reaberto nesta consolidação. A senha enviada no chat **não foi reproduzida nos Markdown**.
- Os testes de sucesso e falhas em mock **não validam entrega real de WhatsApp**. Confirmar cada capacidade no código e com a documentação oficial antes de planejar produção.
