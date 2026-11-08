import type { Campaign } from '@/api/campaigns'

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
