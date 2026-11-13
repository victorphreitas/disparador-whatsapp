import { Lock, PencilLine } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

import type { Campaign, OutcomeType } from '@/api/campaigns'
import { CAMPAIGN_CREATORS } from '@/app/navigation'
import { useAuth, useHasRole } from '@/auth/useAuth'
import { Button } from '@/components/ui/button'
import { formatDateTime, formatUSD } from '@/lib/format'

import { deadlineLabel, rateCeiling, sendRateLabel, sendWindowLabel } from './campaignConfig'
import { OUTCOME_LABELS } from './new/recipientMapping'
import { SendControls } from './SendControls'
import { loadWizard } from './new/wizardStorage'

const outcomeLabel = (outcome: string) =>
  OUTCOME_LABELS.find(({ value }) => value === (outcome as OutcomeType))?.label ?? outcome

const usd = (value: string | null) => (value === null ? null : formatUSD(Number(value)))

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="space-y-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm font-medium">{children}</dd>
      {hint && <dd className="text-xs text-muted-foreground">{hint}</dd>}
    </div>
  )
}

/**
 * O assistente só continua o rascunho salvo nesta sessão do navegador (wizardStorage). Fora disso não há tela
 * que edite um rascunho existente, e o atalho não aparece.
 */
function DraftEditing({ campaignId }: { campaignId: number }) {
  const { user } = useAuth()
  const canEdit = useHasRole(CAMPAIGN_CREATORS)
  const inSession = user !== null && loadWizard(user.id)?.campaignId === campaignId
  if (canEdit && inSession) {
    return (
      <Button asChild variant="outline" size="sm">
        <Link to="/campanhas/nova">
          <PencilLine aria-hidden />
          Continuar no assistente
        </Link>
      </Button>
    )
  }
  return (
    <p className="text-xs text-muted-foreground">
      {canEdit
        ? 'O assistente só continua o rascunho aberto nesta sessão do navegador; este não pode ser editado por esta tela.'
        : 'Seu perfil não edita campanhas.'}
    </p>
  )
}

function configState(campaign: Campaign): { locked: boolean; text: string } {
  switch (campaign.status) {
    case 'draft':
      return {
        locked: false,
        text: 'Rascunho: a configuração ainda pode mudar no assistente de criação, até o início.',
      }
    case 'scheduled':
    case 'running':
    case 'paused':
      return {
        locked: true,
        text: `Bloqueada${campaign.approved_at ? ` desde a aprovação em ${formatDateTime(campaign.approved_at)}` : ''}: público, horário, orçamento e desfechos não mudam depois que a campanha é iniciada. Nesta fase, é possível pausar, retomar ou cancelar; o admin também pode reduzir o ritmo (até o aprovado) e antecipar o prazo final.`,
      }
    case 'completed':
    case 'cancelled':
      return { locked: true, text: 'Campanha encerrada: a configuração fica só para consulta.' }
    default:
      return { locked: true, text: 'Status não reconhecido: a configuração fica só para consulta.' }
  }
}

function startValue(campaign: Campaign): { label: string; value: string } {
  if (campaign.scheduled_at) return { label: 'Início agendado', value: formatDateTime(campaign.scheduled_at) }
  if (campaign.started_at) return { label: 'Início', value: `Imediato, em ${formatDateTime(campaign.started_at)}` }
  return { label: 'Início', value: campaign.status === 'draft' ? 'Definido ao iniciar' : 'Imediato' }
}

function ButtonOutcomes({ outcomes }: { outcomes: Record<string, string> }) {
  const entries = Object.entries(outcomes).sort(([a], [b]) => Number(a) - Number(b))
  if (entries.length === 0) return <>Nenhum definido: a resposta é classificada pelo texto do botão.</>
  return (
    <ul className="space-y-0.5">
      {entries.map(([index, outcome]) => (
        <li key={index}>
          Botão {Number(index) + 1}: {outcomeLabel(outcome)}
        </li>
      ))}
    </ul>
  )
}

export function CampaignConfig({ campaign }: { campaign: Campaign }) {
  const state = configState(campaign)
  const start = startValue(campaign)
  const cap = usd(campaign.budget_cap_usd)
  const estimated = usd(campaign.estimated_cost_usd)
  const simulated = campaign.wa_provider === 'mock'
  const ceiling = rateCeiling(campaign)

  return (
    <section aria-labelledby="configuracao-envio" className="space-y-4 rounded-lg border bg-card p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h2 id="configuracao-envio" className="font-medium">
            Configuração de envio
          </h2>
          <p className="flex gap-1.5 text-sm">
            {state.locked && <Lock className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />}
            {state.text}
          </p>
        </div>
        <div className="flex flex-col items-end gap-2">
          {campaign.status === 'draft' && <DraftEditing campaignId={campaign.id} />}
          <SendControls campaign={campaign} />
        </div>
      </div>

      <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Ritmo de envio" hint="Limite de tentativas por segundo, não garantia de entrega.">
          {sendRateLabel(campaign)}
        </Field>
        {campaign.status !== 'draft' && ceiling !== null && (
          <Field label="Teto do ritmo" hint="O ritmo aprovado no início; o ajuste nunca passa dele.">
            {`até ${ceiling.toLocaleString('pt-BR')} msgs/s`}
          </Field>
        )}
        <Field label="Prazo final" hint="Depois dele nada sai; a fila restante fica como prazo encerrado.">
          {deadlineLabel(campaign)}
        </Field>
        <Field
          label="Horário permitido (diário)"
          hint="Faixa de cada dia, no horário de São Paulo, em que as pendentes podem sair."
        >
          {sendWindowLabel(campaign)}
        </Field>
        <Field label={start.label} hint="Envio único: a campanha não se repete.">
          {start.value}
        </Field>
        <Field
          label="Desfechos dos botões"
          hint="Classificam a resposta no funil; o botão no WhatsApp continua igual. Conta todos os botões do template."
        >
          <ButtonOutcomes outcomes={campaign.button_outcomes} />
        </Field>
      </dl>

      <div className="space-y-2 border-t pt-3">
        <h3 className="text-sm font-medium">Orçamento</h3>
        <dl className="grid gap-4 sm:grid-cols-3">
          <Field
            label="Teto configurado"
            hint={
              cap
                ? 'Conferido pelo custo estimado antes de cada envio. Se for atingido, o sistema pausa a campanha.'
                : undefined
            }
          >
            {cap ?? 'Sem teto'}
          </Field>
          <Field
            label="Custo estimado ao iniciar"
            hint={estimated ? 'Pela tabela de preços configurada. Não é valor cobrado.' : undefined}
          >
            {estimated ?? (campaign.status === 'draft' ? 'Calculado na revisão, antes de iniciar' : 'Não registrado')}
          </Field>
          <Field label="Custo real">
            {simulated
              ? 'Simulação: não há cobrança.'
              : 'Ainda não exibido: o valor cobrado chega pelos webhooks de preço e não está disponível nesta tela.'}
          </Field>
        </dl>
      </div>
    </section>
  )
}
