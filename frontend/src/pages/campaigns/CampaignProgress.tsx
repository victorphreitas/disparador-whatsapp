import { FlaskConical } from 'lucide-react'
import type { ReactNode } from 'react'

import type { RecipientStatus } from '@/api/campaigns'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { formatPercent } from '@/lib/format'

import {
  type CampaignFacts,
  type CampaignOverview,
  describeCampaign,
  formatProgressPercent,
  PROGRESS_STATUSES,
  type RecipientCounts,
} from './campaignProgress'
import { RECIPIENT_STATUS_HELP, RECIPIENT_STATUS_LABELS } from './labels'

const number = (value: number) => value.toLocaleString('pt-BR')

function resultItems(campaign: CampaignFacts, overview: CampaignOverview): string[] {
  const items =
    campaign.status === 'cancelled'
      ? [`Não enviadas: ${number(overview.notSent)}`]
      : [`Pendentes: ${number(overview.pending)}`, `Adiadas: ${number(overview.deferred)}`]
  return overview.unclassified > 0
    ? [...items, `Não reconhecidos: ${number(overview.unclassified)}`]
    : items
}

function StatusLegend({ counts, unclassified }: { counts: RecipientCounts; unclassified: number }) {
  const help = PROGRESS_STATUSES.flatMap((status) => {
    const text = RECIPIENT_STATUS_HELP[status]
    return text && (counts[status] ?? 0) > 0 ? [[RECIPIENT_STATUS_LABELS[status], text]] : []
  })
  if (unclassified > 0) {
    help.push([
      'Não reconhecido',
      'Esta tela não conhece o status destas linhas, por isso elas não contam como processadas.',
    ])
  }
  if (help.length === 0) return null
  return (
    <ul aria-label="O que significam estes status" className="mt-4 space-y-1 border-t pt-3 text-xs">
      {help.map(([label, text]) => (
        <li key={label} className="text-muted-foreground">
          <strong className="font-medium text-foreground">{label}:</strong> {text}
        </li>
      ))}
    </ul>
  )
}

/** dt e dd lado a lado: o leitor de tela lê o rótulo e o valor juntos. */
function Counter({ label, children, muted = false }: { label: string; children: ReactNode; muted?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className={muted ? 'tabular-nums text-muted-foreground' : 'font-medium tabular-nums'}>{children}</dd>
    </div>
  )
}

function Group({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="space-y-2 rounded-md border p-3">
      <div>
        <h3 className="text-sm font-medium">{title}</h3>
        <p className="text-xs text-muted-foreground">{description}</p>
      </div>
      <dl className="space-y-1">{children}</dl>
    </section>
  )
}

const of = (part: number, whole: number, noun: string) =>
  whole > 0 ? `${number(part)} de ${number(whole)} ${noun} (${formatPercent(part / whole)})` : number(part)

export function CampaignProgress({
  campaign,
  onShowDeferred,
}: {
  campaign: CampaignFacts
  /** Leva à lista de destinatários filtrada pelos adiados. */
  onShowDeferred?: () => void
}) {
  const counts = campaign.counts ?? {}
  const overview = describeCampaign(campaign)
  const { valid, sent, percent, processed, processedPercent, skipped, unclassified } = overview
  const simulated = campaign.wa_provider === 'mock'
  const count = (status: RecipientStatus) => number(counts[status] ?? 0)
  const processedLabel =
    valid > 0
      ? `${number(processed)} de ${number(valid)} processadas`
      : 'Nenhum destinatário válido para processar'

  return (
    <section aria-label="Progresso do envio" className="rounded-lg border bg-card p-4">
      {simulated && (
        <p className="mb-3 flex items-center gap-2 rounded-md bg-amber-100 px-3 py-2 text-sm text-amber-900">
          <FlaskConical className="size-4 shrink-0" aria-hidden />
          Simulação: nenhum contato recebeu mensagens. Aceite, entrega e leitura vêm do provedor simulado.
        </p>
      )}
      <div className="flex items-baseline justify-between gap-3">
        <div>
          <p className="font-medium">{overview.stateLabel}</p>
          <p className="text-sm text-muted-foreground">{processedLabel}</p>
        </div>
        <p className="font-display text-2xl font-semibold tabular-nums">
          {formatProgressPercent(processedPercent)}
        </p>
      </div>
      <Progress value={processedPercent} aria-label={processedLabel} className="mt-2" />
      {overview.stateExplanation && <p className="mt-2 text-sm">{overview.stateExplanation}</p>}
      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-sm">
        <p className="font-medium">
          Aceitas: {number(sent)} de {number(valid)} ({formatProgressPercent(percent)})
        </p>
        {resultItems(campaign, overview).map((item) => (
          <p key={item}>{item}</p>
        ))}
        {skipped > 0 && (
          <p className="text-muted-foreground">Ignorados: {number(skipped)} (fora das válidas)</p>
        )}
      </div>

      <div className="mt-4 grid gap-3 lg:grid-cols-3">
        <Group
          title={simulated ? 'Resultados (simulados)' : 'Resultados'}
          description={`Das ${number(valid)} válidas. Entregue só conta com confirmação do provedor.`}
        >
          <Counter label="Aceitas pelo provedor">{of(sent, valid, 'válidas')}</Counter>
          <Counter label="Entregues">{of(overview.delivered, sent, 'aceitas')}</Counter>
          <Counter label="Lidas" muted>
            {count('read')}
          </Counter>
          <Counter label="Aceitas sem confirmação de entrega" muted>
            {number(overview.acceptedOnly)}
          </Counter>
          <Counter label={RECIPIENT_STATUS_LABELS.failed}>{count('failed')}</Counter>
          <Counter label={RECIPIENT_STATUS_LABELS.unknown}>{count('unknown')}</Counter>
          <Counter label="Suprimidos no envio">{count('suppressed')}</Counter>
          <Counter label={RECIPIENT_STATUS_LABELS.cancelled}>{count('cancelled')}</Counter>
          {(counts.expired ?? 0) > 0 && (
            <Counter label={RECIPIENT_STATUS_LABELS.expired}>{count('expired')}</Counter>
          )}
        </Group>

        <Group title="Envios pendentes" description="Ainda podem sair, conforme horário, ritmo e limites.">
          {(counts.draft ?? 0) > 0 && <Counter label={RECIPIENT_STATUS_LABELS.draft}>{count('draft')}</Counter>}
          <Counter label={RECIPIENT_STATUS_LABELS.queued}>{count('queued')}</Counter>
          <Counter label={RECIPIENT_STATUS_LABELS.sending}>{count('sending')}</Counter>
          <Counter label={RECIPIENT_STATUS_LABELS.deferred}>{count('deferred')}</Counter>
          {overview.deferred > 0 && onShowDeferred && (
            <div className="pt-1">
              <Button variant="outline" size="sm" onClick={onShowDeferred}>
                Ver destinatários adiados
              </Button>
            </div>
          )}
        </Group>

        <Group title="Contatos excluídos" description="Ficaram de fora na validação e não entram nas válidas.">
          <Counter label="Ignorados na validação">{number(skipped)}</Counter>
          {unclassified > 0 && <Counter label="Status não reconhecido">{number(unclassified)}</Counter>}
        </Group>
      </div>
      <StatusLegend counts={counts} unclassified={unclassified} />
    </section>
  )
}
