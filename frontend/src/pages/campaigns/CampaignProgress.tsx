import type { RecipientStatus } from '@/api/campaigns'
import { Progress } from '@/components/ui/progress'
import { formatPercent } from '@/lib/format'

import { type RecipientCounts, PROGRESS_STATUSES, summarizeProgress } from './campaignProgress'
import { RECIPIENT_STATUS_LABELS } from './labels'

export function CampaignProgress({ counts }: { counts: RecipientCounts }) {
  const { valid, sent, percent } = summarizeProgress(counts)
  const sentLabel = `${sent.toLocaleString('pt-BR')} de ${valid.toLocaleString('pt-BR')} enviadas`

  return (
    <section aria-label="Progresso do envio" className="rounded-lg border bg-card p-4">
      <div className="flex items-baseline justify-between gap-3">
        <p className="text-sm text-muted-foreground">{sentLabel}</p>
        <p className="font-display text-2xl font-semibold tabular-nums">
          {formatPercent(percent / 100)}
        </p>
      </div>
      <Progress value={percent} aria-label={sentLabel} className="mt-2" />
      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-5">
        {PROGRESS_STATUSES.map((status: RecipientStatus) => (
          <div key={status}>
            <dt className="text-xs text-muted-foreground">{RECIPIENT_STATUS_LABELS[status]}</dt>
            <dd className="font-medium tabular-nums">
              {(counts[status] ?? 0).toLocaleString('pt-BR')}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
