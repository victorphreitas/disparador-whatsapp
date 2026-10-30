import type { RecipientStatus } from '@/api/campaigns'

export type RecipientCounts = Record<string, number>

/** Contadores da tela de progresso, na ordem do envio. */
export const PROGRESS_STATUSES: readonly RecipientStatus[] = [
  'queued',
  'sending',
  'sent',
  'delivered',
  'read',
  'failed',
  'deferred',
  'suppressed',
  'unknown',
  'cancelled',
]

// Aceitas pela API e ainda sem falha. Quem falha depois do aceite sai da conta até o funil do F05.
const SENT_STATUSES: readonly RecipientStatus[] = ['sent', 'delivered', 'read']

export interface ProgressSummary {
  valid: number
  sent: number
  failed: number
  /** 0 a 100. */
  percent: number
}

export function summarizeProgress(counts: RecipientCounts): ProgressSummary {
  const total = (statuses: readonly string[]) =>
    statuses.reduce((sum, status) => sum + (counts[status] ?? 0), 0)
  const valid = total(Object.keys(counts).filter((status) => status !== 'skipped'))
  const sent = total(SENT_STATUSES)
  return {
    valid,
    sent,
    failed: counts.failed ?? 0,
    percent: valid > 0 ? Math.min(100, (sent / valid) * 100) : 0,
  }
}
