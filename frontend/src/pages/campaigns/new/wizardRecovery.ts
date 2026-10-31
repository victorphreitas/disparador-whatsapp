import { ApiError } from '@/api/client'

/** O que o assistente faz depois de uma recusa. */
export type RecoveryAction =
  | 'revalidate'
  | 'review_config'
  | 'budget'
  | 'schedule'
  | 'stop'
  | 'verify_start'
  | 'none'

export interface Recovery {
  action: RecoveryAction
  title: string
  message: string
  hint?: string
}

type RecoveryRule = Omit<Recovery, 'message'>

const REVALIDATE_HINT = 'Valide os destinatários de novo. O mapeamento continua aqui.'

const RULES: Record<string, RecoveryRule> = {
  recipients_changed: {
    action: 'revalidate',
    title: 'A lista de destinatários mudou',
    hint: REVALIDATE_HINT,
  },
  campaign_config_changed: {
    action: 'review_config',
    title: 'A configuração de envio mudou',
    hint: 'Confira os valores atuais e confirme de novo.',
  },
  template_changed: {
    action: 'revalidate',
    title: 'Um template mudou depois da validação',
    hint: REVALIDATE_HINT,
  },
  template_not_approved: {
    action: 'revalidate',
    title: 'Um template não está mais aprovado',
    hint: REVALIDATE_HINT,
  },
  template_category_unsupported: {
    action: 'revalidate',
    title: 'A categoria de um template não pode ser enviada',
    hint: REVALIDATE_HINT,
  },
  no_valid_recipients: {
    action: 'revalidate',
    title: 'Nenhum destinatário válido',
    hint: 'Corrija o arquivo ou o mapeamento e valide de novo.',
  },
  budget_exceeded: {
    action: 'budget',
    title: 'O custo passa do teto de orçamento',
    hint: 'Ajuste o teto de orçamento nesta etapa.',
  },
  scheduled_in_past: { action: 'schedule', title: 'Horário de agendamento inválido' },
  campaign_not_draft: { action: 'stop', title: 'Esta campanha não pode mais ser editada' },
}

const START_FAILED =
  'A resposta do servidor não chegou, então a campanha pode ter sido iniciada. Nada será repetido sozinho.'

export const NOT_STARTED: Recovery = {
  action: 'none',
  title: 'A campanha não foi iniciada',
  message: 'Ela continua em rascunho. Você pode tentar de novo quando quiser.',
}

export const START_UNVERIFIED: Recovery = {
  action: 'verify_start',
  title: 'Não foi possível conferir a campanha',
  message: `${START_FAILED} Verifique o estado antes de tentar de novo.`,
}

/** Só uma recusa explícita da API prova que o start não aconteceu: o resto precisa ser conferido. */
export function recoveryFor(error: unknown): Recovery {
  const ambiguous = !(error instanceof ApiError) || error.status === 0 || error.status >= 500
  if (ambiguous) {
    return { action: 'verify_start', title: 'Conferindo a campanha', message: START_FAILED }
  }
  const rule = RULES[error.code]
  return rule
    ? { ...rule, message: error.message }
    : { action: 'none', title: 'Não foi possível continuar', message: error.message }
}

export function isCampaignNotDraft(error: unknown): boolean {
  return error instanceof ApiError && error.code === 'campaign_not_draft'
}

export function isConfigConflict(error: unknown): boolean {
  return error instanceof ApiError && error.code === 'campaign_config_changed'
}
