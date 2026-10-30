import type { RecipientStatus } from '@/api/campaigns'
import { Progress } from '@/components/ui/progress'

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

export function CampaignProgress({ campaign }: { campaign: CampaignFacts }) {
  const counts = campaign.counts ?? {}
  const overview = describeCampaign(campaign)
  const { valid, sent, percent, processed, processedPercent, skipped, unclassified } = overview
  const processedLabel =
    valid > 0
      ? `${number(processed)} de ${number(valid)} processadas`
      : 'Nenhum destinatário válido para processar'

  return (
    <section aria-label="Progresso do envio" className="rounded-lg border bg-card p-4">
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
      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-5">
        {PROGRESS_STATUSES.map((status: RecipientStatus) => (
          <div key={status}>
            <dt className="text-xs text-muted-foreground">{RECIPIENT_STATUS_LABELS[status]}</dt>
            <dd className="font-medium tabular-nums">{number(counts[status] ?? 0)}</dd>
          </div>
        ))}
      </dl>
      <StatusLegend counts={counts} unclassified={unclassified} />
    </section>
  )
}
