import type { Estimate } from '@/api/campaigns'
import type { Template } from '@/api/templates'
import { type LocalTimeIssue, saoPauloLocalToIso } from '@/lib/timezone'

import { resolveFileTemplates } from '../templateMapping'
import {
  configReview,
  hasConfigConflict,
  isReadyToStart,
  type Schedule,
  type WizardCsv,
  type WizardState,
} from '../wizardReducer'

const LOCAL_TIME_ISSUES: Record<LocalTimeIssue, string> = {
  invalid: 'Informe uma data e hora válidas.',
  nonexistent:
    'Esse horário não existe em São Paulo: o relógio pulou essa hora ao entrar no horário de verão. Escolha outro.',
  ambiguous:
    'Esse horário acontece duas vezes em São Paulo, na saída do horário de verão. Escolha outro.',
}

/** `message` diz por que o horário não serve; sem ela, `scheduledAt` ausente significa começar agora. */
export interface ScheduleCheck {
  scheduledAt?: string
  message?: string
}

/**
 * O instante vem do offset explícito: comparar não depende do fuso do navegador. `refused` é o que a API
 * deu por vencido: se este relógio está atrasado, só um horário depois dele tem chance de ser aceito.
 */
export function checkSchedule(
  schedule: Schedule,
  now: Date = new Date(),
  refused: string | null = null,
): ScheduleCheck {
  if (schedule.mode === 'now') return {}
  if (!schedule.localDateTime) return { message: 'Escolha a data e a hora do início.' }
  const { iso, issue } = saoPauloLocalToIso(schedule.localDateTime)
  if (!iso) return { message: LOCAL_TIME_ISSUES[issue] }
  const refusedIso = refused ? saoPauloLocalToIso(refused).iso : undefined
  const earliest = Math.max(now.getTime(), refusedIso ? Date.parse(refusedIso) : 0)
  if (Date.parse(iso) <= earliest) {
    return { message: 'Esse horário já passou. Escolha um horário futuro.' }
  }
  return { scheduledAt: iso }
}

/** O horário escolhido, conferido com o relógio local e com a última recusa da API. */
export function currentSchedule({ schedule, refusedSchedule }: WizardState): ScheduleCheck {
  return checkSchedule(schedule, new Date(), refusedSchedule)
}

/** Compara os relógios de São Paulo: início inclusivo e fim exclusivo, como o worker (D33). */
export function isOutsideWindow(local: string, windowStart: string, windowEnd: string): boolean {
  if (!windowStart || !windowEnd) return false
  const time = local.slice(11, 16)
  return time < windowStart || time >= windowEnd
}

interface EstimateState {
  data?: Estimate
  isError: boolean
  isFetching: boolean
}

/** Por que não dá para iniciar agora. Quem decide de verdade é a API: isto só evita pedir o impossível. */
export function startBlockReason(
  state: WizardState,
  estimate: EstimateState,
  schedule: ScheduleCheck,
): string | null {
  if (state.startGuard !== 'ready') return 'Confira a situação da campanha antes de tentar de novo.'
  if (configReview(state) !== 'current' || hasConfigConflict(state)) {
    return 'Confirme a configuração de envio para continuar.'
  }
  if (!isReadyToStart(state)) return 'A validação dos destinatários não está atual.'
  if (estimate.isError) return 'A estimativa não está disponível.'
  if (!estimate.data || estimate.isFetching) return 'Calculando a estimativa…'
  const { valid, budget_ok: budgetOk } = estimate.data
  if (!budgetOk) return 'O custo máximo estimado passa do teto de orçamento.'
  if (valid === 0) return 'A campanha não tem destinatários válidos.'
  if (valid !== state.lastUpload?.result.valid) {
    return 'A estimativa não confere com a validação. Valide os destinatários de novo.'
  }
  return schedule.message ?? null
}

export function isNameConfirmed(typed: string, name: string): boolean {
  return typed.trim() === name.trim()
}

/** Sem o arquivo, depois de retomar, a coluna diz de onde vêm os templates, mas não quais são. */
export function templateNames(
  mapping: WizardState['mapping'],
  csv: WizardCsv | null,
  templates: readonly Template[],
): string {
  const { template } = mapping
  const label = ({ name, language }: Template) => `${name} (${language})`
  if (template.mode === 'fixed') {
    const found = templates.find(({ id }) => id === template.templateId)
    return found ? label(found) : `Template #${template.templateId}`
  }
  const fromColumn = `Definidos pela coluna "${template.column}"`
  if (!csv) return fromColumn
  const used = resolveFileTemplates(csv, mapping, templates).templates
  return used.length > 0 ? used.map(label).join(', ') : fromColumn
}
