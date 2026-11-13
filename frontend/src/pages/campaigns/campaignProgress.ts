import type { Campaign, Recipient, RecipientStatus } from '@/api/campaigns'
import { formatDateTime, formatPercent } from '@/lib/format'

import { campaignStatusBadge } from './labels'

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
  'expired',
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
  'expired',
]

// 'sending' fica de fora: em campanha cancelada, a linha em voo ainda pode ter sido aceita.
const NOT_SENT_STATUSES: readonly RecipientStatus[] = ['draft', 'queued', 'deferred', 'cancelled', 'expired']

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

export type CampaignFacts = Pick<Campaign, 'status' | 'counts' | 'scheduled_at' | 'pause_reason'> &
  Partial<Pick<Campaign, 'wa_provider'>>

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
  /** Por que a campanha está como está, só com o que os contadores e o contrato garantem. */
  stateExplanation: string | null
  /** Retomada (ou pausada) antes do início agendado: as linhas só ficam elegíveis em `scheduled_at`. */
  waitingForSchedule: boolean
  /** Entregues ao contato: 'delivered' e 'read' (o status só avança, então lida já foi entregue). */
  delivered: number
  read: number
  /** Aceitas e ainda sem confirmação de entrega. */
  acceptedOnly: number
}

type StateFacts = Pick<CampaignFacts, 'status' | 'scheduled_at'> &
  Pick<CampaignOverview, 'valid' | 'failed' | 'deferred' | 'notSent' | 'unclassified' | 'waitingForSchedule'> & {
    counts: RecipientCounts
  }

/**
 * Estado operacional. É rótulo de tela: o status da campanha no backend não muda.
 * Descreve as linhas, não o worker: 'queued' sem 'sending' pode estar esperando janela ou limite.
 */
function operationalState(facts: StateFacts): string {
  const { counts } = facts
  const unknown = counts.unknown ?? 0
  const base = campaignStatusBadge(facts.status).label
  switch (facts.status) {
    case 'scheduled':
      return facts.scheduled_at ? `Agendada para ${formatDateTime(facts.scheduled_at)}` : base
    case 'running':
      if ((counts.sending ?? 0) > 0) return 'Enviando mensagens'
      if (facts.waitingForSchedule && facts.scheduled_at) {
        return `Retomada · aguardando o início agendado para ${formatDateTime(facts.scheduled_at)}`
      }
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

const plural = (value: number, singular: string, many: string) => (value === 1 ? singular : many)

/**
 * Explica a espera sem inventar dados: a API não dá a próxima data agregada, nem diz se o worker está fora da
 * janela ou no limite diário. Por isso as causas possíveis aparecem como possíveis.
 */
function stateExplanation(facts: StateFacts & { pending: number }): string | null {
  const { counts, deferred } = facts
  const sending = counts.sending ?? 0
  const queued = counts.queued ?? 0
  const unknown = counts.unknown ?? 0
  const deferredText =
    deferred > 0
      ? `${countOf(deferred, 'mensagem adiada', 'mensagens adiadas')} pelo WhatsApp por limite do contato: o sistema tenta de novo uma única vez, depois de pelo menos 24 horas. A data de cada uma está na lista de destinatários adiados.`
      : null
  switch (facts.status) {
    case 'draft':
      return 'Ainda não iniciada: nenhuma mensagem foi enviada.'
    case 'scheduled':
      return facts.scheduled_at
        ? `O envio começa em ${formatDateTime(facts.scheduled_at)}, horário de São Paulo, e depois segue só dentro do horário permitido de cada dia. É um envio único: a campanha não se repete.`
        : null
    case 'running': {
      if (facts.waitingForSchedule) {
        return 'A campanha foi retomada antes do início agendado: as mensagens só ficam elegíveis a partir desse horário. Retomar não antecipa o início, e a campanha não se repete.'
      }
      if (sending > 0 || queued > 0) {
        const queue =
          'As mensagens na fila saem no ritmo configurado e só dentro do horário permitido do dia. Também podem aguardar o limite diário de contatos ou uma nova tentativa depois de um erro temporário.'
        return deferredText ? `${queue} Além delas, ${deferredText}` : queue
      }
      if (deferred > 0) {
        return `A fila está vazia, mas a campanha continua em andamento: ${deferredText} Ela termina quando essas tentativas acabarem.`
      }
      return null
    }
    case 'paused':
      return facts.waitingForSchedule && facts.scheduled_at
        ? `Ao retomar, o envio só começa no início agendado, ${formatDateTime(facts.scheduled_at)}.`
        : facts.pending + deferred > 0
          ? `Nada sai enquanto estiver pausada: ${countOf(facts.pending + deferred, 'mensagem aguarda', 'mensagens aguardam')} a retomada.`
          : null
    case 'completed': {
      const parts: string[] = []
      if (facts.failed > 0) {
        parts.push(`${countOf(facts.failed, 'falha definitiva', 'falhas definitivas')}: não serão reenviadas. Veja a aba Falhas.`)
      }
      if (unknown > 0) {
        parts.push(
          `${countOf(unknown, 'envio', 'envios')} com resultado desconhecido: o provedor pode ter aceitado. Não ${plural(unknown, 'será reenviado', 'serão reenviados')}; a confirmação depende do webhook.`,
        )
      }
      if (facts.valid === 0) parts.push('Nenhum destinatário válido: nada foi enviado.')
      return parts.length > 0 ? parts.join(' ') : null
    }
    case 'cancelled':
      return facts.notSent > 0
        ? `${countOf(facts.notSent, 'mensagem não foi enviada e não será', 'mensagens não foram enviadas e não serão')}.`
        : null
    default:
      return 'A tela não reconhece este status da campanha: os contadores abaixo são os do servidor.'
  }
}

/** Indicadores da campanha. Lista e detalhe usam esta função, para nunca divergirem. */
export function describeCampaign(campaign: CampaignFacts, now = Date.now()): CampaignOverview {
  const counts = campaign.counts ?? {}
  const summary = summarizeProgress(counts)
  const processed = totalOf(counts, PROCESSED_STATUSES)
  // O resume sempre volta a 'running', mesmo antes de scheduled_at; as linhas seguem com next_attempt_at nele.
  const waitingForSchedule =
    (campaign.status === 'running' || campaign.status === 'paused') &&
    campaign.scheduled_at !== null &&
    new Date(campaign.scheduled_at).getTime() > now &&
    processed === 0 &&
    (counts.sending ?? 0) === 0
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
    waitingForSchedule,
  }
  const stateFacts = { ...facts, counts, status: campaign.status, scheduled_at: campaign.scheduled_at }
  return {
    ...summary,
    ...facts,
    skipped: counts.skipped ?? 0,
    processed,
    processedPercent: summary.valid > 0 ? (processed / summary.valid) * 100 : 0,
    stateLabel: operationalState(stateFacts),
    stateDetail: campaign.status === 'paused' ? campaign.pause_reason : null,
    stateExplanation: stateExplanation(stateFacts),
    delivered: (counts.delivered ?? 0) + (counts.read ?? 0),
    read: counts.read ?? 0,
    acceptedOnly: counts.sent ?? 0,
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
