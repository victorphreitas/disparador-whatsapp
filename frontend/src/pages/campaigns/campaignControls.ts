import type { Campaign, CampaignStatus } from '@/api/campaigns'
import { ApiError } from '@/api/client'

import { summarizeProgress } from './campaignProgress'

export type CampaignAction = 'pause' | 'resume' | 'cancel'

/**
 * Espelha TRANSITIONS de campaign_state.py. Retomar só existe a partir de 'paused' (rota /resume). Iniciar um
 * rascunho é do assistente, não desta tela.
 */
const ACTIONS: Record<CampaignStatus, readonly CampaignAction[]> = {
  draft: ['cancel'],
  scheduled: ['pause', 'cancel'],
  running: ['pause', 'cancel'],
  paused: ['resume', 'cancel'],
  completed: [],
  cancelled: [],
}

/** Status que a tela não conhece não ganha ação: o servidor decidiria por ela. */
export function availableActions(status: string): readonly CampaignAction[] {
  return ACTIONS[status as CampaignStatus] ?? []
}

/** Contagens que cada ação afeta, lidas do `counts` da API (retrato do último GET). */
export interface ActionImpact {
  /** queued + deferred: o cancelamento as marca como canceladas. */
  pending: number
  /** Linhas com envio em andamento: podem já ter sido autorizadas ao provedor. */
  sending: number
  /** sent + delivered + read: o provedor já aceitou; nada desta tela as desfaz. */
  accepted: number
  /** Válidas de um rascunho: nunca entraram na fila. */
  draft: number
}

export function actionImpact(campaign: Pick<Campaign, 'counts'>): ActionImpact {
  const counts = campaign.counts ?? {}
  return {
    pending: (counts.queued ?? 0) + (counts.deferred ?? 0),
    sending: counts.sending ?? 0,
    accepted: summarizeProgress(counts).sent,
    draft: counts.draft ?? 0,
  }
}

export type ActionFailure =
  /** O estado mudou no servidor (409): a ação não vale mais. */
  | { kind: 'conflict'; message: string }
  /** 403: o papel não permite (pode ter mudado depois do login). */
  | { kind: 'forbidden'; message: string }
  /** Rede ou 5xx: não se sabe se o servidor aplicou. */
  | { kind: 'unknown'; message: string }

export function classifyActionError(error: unknown): ActionFailure {
  if (error instanceof ApiError && error.status === 409) return { kind: 'conflict', message: error.message }
  if (error instanceof ApiError && error.status === 403) {
    return { kind: 'forbidden', message: 'Seu usuário não tem permissão para esta ação.' }
  }
  const message = error instanceof Error && error.message ? error.message : 'Falha de comunicação.'
  return { kind: 'unknown', message }
}
