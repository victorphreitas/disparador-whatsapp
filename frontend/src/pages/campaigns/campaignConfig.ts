import type { Campaign } from '@/api/campaigns'
import { formatDateTime } from '@/lib/format'

export const SYSTEM_DEFAULT = 'Padrão do sistema'

export function sendWindowLabel({
  send_window_start: start,
  send_window_end: end,
}: Pick<Campaign, 'send_window_start' | 'send_window_end'>): string {
  return start && end ? `${start.slice(0, 5)} às ${end.slice(0, 5)}` : SYSTEM_DEFAULT
}

export function sendRateLabel({ rate_per_second: rate }: Pick<Campaign, 'rate_per_second'>): string {
  return rate ? `${Number(rate).toLocaleString('pt-BR')} msgs/s` : SYSTEM_DEFAULT
}

export const formatCount = (value: number) => value.toLocaleString('pt-BR')

export const countOf = (value: number, singular: string, plural: string) =>
  `${formatCount(value)} ${value === 1 ? singular : plural}`

/** Início agendado ainda no futuro: retomar não antecipa o envio. */
export function startsLater(campaign: Pick<Campaign, 'scheduled_at'>, now = Date.now()): boolean {
  return campaign.scheduled_at !== null && new Date(campaign.scheduled_at).getTime() > now
}

/** Degraus oferecidos ao admin; só aparecem os que ficam até o teto aprovado. */
export const RATE_STEPS = [1, 0.5, 0.2, 0.1, 0.05, 0.02] as const

export const RATE_EDITABLE: readonly string[] = ['scheduled', 'running', 'paused']
export const DEADLINE_EDITABLE: readonly string[] = ['draft', ...RATE_EDITABLE]

export const rateText = (rate: number) => `${rate.toLocaleString('pt-BR')} msg/s`

/** Teto do ajuste: o ritmo aprovado no início (campanhas antigas sem teto usam o ritmo atual). */
export function rateCeiling(campaign: Pick<Campaign, 'rate_ceiling_per_second' | 'rate_per_second'>): number | null {
  const value = campaign.rate_ceiling_per_second ?? campaign.rate_per_second
  return value === null || value === undefined ? null : Number(value)
}

export function rateOptions(ceiling: number | null): number[] {
  if (ceiling === null) return []
  const steps = RATE_STEPS.filter((step) => step <= ceiling)
  return steps.includes(ceiling as (typeof RATE_STEPS)[number]) ? steps : [ceiling, ...steps]
}

export function deadlineLabel(campaign: Pick<Campaign, 'send_deadline'>): string {
  return campaign.send_deadline ? formatDateTime(campaign.send_deadline) : 'Sem prazo final'
}
