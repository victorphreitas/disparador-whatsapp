import type { Campaign, Recipient, RecipientStatus } from '@/api/campaigns'
import { formatDateTime, formatPercent } from '@/lib/format'

import { CAMPAIGN_STATUS_BADGES } from './labels'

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

// Ainda vão sair. 'deferred' fica à parte: só volta depois de pelo menos 24 h.
const PENDING_STATUSES: readonly RecipientStatus[] = ['draft', 'queued', 'sending']

// Lista fechada: status que a tela não conhece nunca vira "processado" por eliminação.
const PROCESSED_STATUSES: readonly RecipientStatus[] = [
  ...SENT_STATUSES,
  'failed',
  'suppressed',
  'cancelled',
  'unknown',
]

// 'sending' fica de fora: em campanha cancelada, a linha em voo ainda pode ter sido aceita.
const NOT_SENT_STATUSES: readonly RecipientStatus[] = ['draft', 'queued', 'deferred', 'cancelled']

const KNOWN_STATUSES: readonly string[] = [
  ...PENDING_STATUSES,
  ...PROCESSED_STATUSES,
  'deferred',
  'skipped',
]

function totalOf(counts: RecipientCounts, statuses: readonly string[]): number {
  return statuses.reduce((sum, status) => sum + (counts[status] ?? 0), 0)
}

function countOf(value: number, singular: string, plural: string): string {
  return `${value.toLocaleString('pt-BR')} ${value === 1 ? singular : plural}`
}

export interface ProgressSummary {
  valid: number
  sent: number
  failed: number
  /** 0 a 100. */
  percent: number
}

export function summarizeProgress(counts: RecipientCounts): ProgressSummary {
  const valid = totalOf(
    counts,
    Object.keys(counts).filter((status) => status !== 'skipped'),
  )
  const sent = totalOf(counts, SENT_STATUSES)
  return {
    valid,
    sent,
    failed: counts.failed ?? 0,
    percent: valid > 0 ? Math.min(100, (sent / valid) * 100) : 0,
  }
}

export type CampaignFacts = Pick<Campaign, 'status' | 'counts' | 'scheduled_at' | 'pause_reason'>

export interface CampaignOverview extends ProgressSummary {
  skipped: number
  processed: number
  /** Valor real, 0 a 100. Para exibir, use `formatProgressPercent`. */
  processedPercent: number
  pending: number
  deferred: number
  notSent: number
  /** Status que esta tela não conhece. Não confundir com o status conhecido 'unknown'. */
  unclassified: number
  stateLabel: string
  stateDetail: string | null
}

type StateFacts = Pick<CampaignFacts, 'status' | 'scheduled_at'> &
  Pick<CampaignOverview, 'valid' | 'failed' | 'deferred' | 'notSent' | 'unclassified'> & {
    counts: RecipientCounts
  }

/**
 * Estado operacional. É rótulo de tela: o status da campanha no backend não muda.
 * Descreve as linhas, não o worker: 'queued' sem 'sending' pode estar esperando janela ou limite.
 */
function operationalState(facts: StateFacts): string {
  const { counts } = facts
  const unknown = counts.unknown ?? 0
  const base = CAMPAIGN_STATUS_BADGES[facts.status].label
  switch (facts.status) {
    case 'scheduled':
      return facts.scheduled_at ? `Agendada para ${formatDateTime(facts.scheduled_at)}` : base
    case 'running':
      if ((counts.sending ?? 0) > 0) return 'Enviando mensagens'
      if ((counts.queued ?? 0) > 0) return 'Na fila para envio'
      if ((counts.draft ?? 0) > 0 || facts.unclassified > 0) return base
      return facts.deferred > 0 ? 'Aguardando próxima tentativa' : 'Finalizando'
    case 'completed': {
      if (facts.valid === 0) return 'Concluída sem envios'
      const finished = facts.failed > 0 ? 'Concluída com falhas' : base
      if (unknown === 0) return finished
      const waiting = countOf(unknown, 'envio aguardando', 'envios aguardando')
      return `${finished} · ${waiting} reconciliação`
    }
    case 'cancelled':
      return facts.notSent > 0
        ? `${base} · ${countOf(facts.notSent, 'não enviada', 'não enviadas')}`
        : base
    default:
      return base
  }
}

/** Indicadores da campanha. Lista e detalhe usam esta função, para nunca divergirem. */
export function describeCampaign(campaign: CampaignFacts): CampaignOverview {
  const counts = campaign.counts ?? {}
  const summary = summarizeProgress(counts)
  const processed = totalOf(counts, PROCESSED_STATUSES)
  const facts = {
    valid: summary.valid,
    failed: summary.failed,
    pending: totalOf(counts, PENDING_STATUSES),
    deferred: counts.deferred ?? 0,
    notSent: totalOf(counts, NOT_SENT_STATUSES),
    unclassified: totalOf(
      counts,
      Object.keys(counts).filter((status) => !KNOWN_STATUSES.includes(status)),
    ),
  }
  return {
    ...summary,
    ...facts,
    skipped: counts.skipped ?? 0,
    processed,
    processedPercent: summary.valid > 0 ? (processed / summary.valid) * 100 : 0,
    stateLabel: operationalState({
      ...facts,
      counts,
      status: campaign.status,
      scheduled_at: campaign.scheduled_at,
    }),
    stateDetail: campaign.status === 'paused' ? campaign.pause_reason : null,
  }
}

/** Só para exibir: sem o teto, 9.999 de 10.000 arredondaria para 100% com pendência aberta. */
export function formatProgressPercent(percent: number): string {
  return formatPercent((percent < 100 ? Math.min(percent, 99.9) : percent) / 100)
}

/** A data é elegibilidade: janela, pausa e limite de 24 h ainda podem atrasar o envio. */
export function nextAttemptLabel(recipient: Recipient, now = Date.now()): string | null {
  const { status, attempts, next_attempt_at: nextAttemptAt } = recipient
  if ((status !== 'queued' && status !== 'deferred') || attempts === 0 || !nextAttemptAt) {
    return null
  }
  const when = formatDateTime(nextAttemptAt)
  return new Date(nextAttemptAt).getTime() > now
    ? `Próxima tentativa: a partir de ${when}`
    : `Elegível para nova tentativa desde ${when}`
}
