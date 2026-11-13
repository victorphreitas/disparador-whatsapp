import type { Funnel } from '@/api/campaigns'

/** Só para testes: o cenário Bodytech do v1.2 como o servidor devolve (87 aceitas, 69 entregues...). */
export function bodytechFunnel(overrides: Partial<Funnel> = {}): Funnel {
  const stage = (count: number, of: Funnel['stages']['replied']['of'], base: number) => ({
    count,
    of,
    rate: base ? Math.round((count / base) * 10_000) / 10_000 : null,
  })
  return {
    campaign_id: 7,
    provider: 'mock',
    simulated: true,
    as_of: '2026-11-06T18:00:00Z',
    eligible: 87,
    stages: {
      accepted: stage(87, 'eligible', 87),
      delivered: { ...stage(69, 'accepted', 87), confirmed_only: true },
      replied: stage(13, 'delivered', 69),
      interest: { ...stage(9, 'delivered', 69), over_replied: 0.6923 },
      rejection: stage(4, 'delivered', 69),
      opt_out: stage(0, 'delivered', 69),
      photos: stage(0, 'delivered', 69),
      other: stage(0, 'delivered', 69),
      no_outcome: stage(0, 'replied', 13),
      no_reply: stage(56, 'delivered', 69),
    },
    read_min: { ...stage(20, 'delivered', 69), indicative: true },
    delivery_inferred: { count: 2, replies: 2, note: '' },
    weakly_related_replies: { count: 3, recipients: 3, note: '' },
    needs_review: { count: 1 },
    replies: {
      confirmed: stage(13, 'delivered', 69),
      confirmed_direct: 12,
      confirmed_by_user: 1,
      inferred: stage(5, 'delivered', 69),
      identified: stage(18, 'delivered', 69),
      ambiguous: { messages: 2, contacts: 1 },
      reacted: stage(4, 'delivered', 69),
      inferred_window_hours: 24,
      note: '',
    },
    manual_sales: { count: 0, value_brl: '0', note: '' },
    not_accepted: { failed: 0, unknown: 1, waiting: 0, cancelled: 0, expired: 0 },
    not_delivered: { failed: 0, rescheduled: 0, pending: 18, expired: 0 },
    excluded: { skipped: 0, suppressed: 0 },
    cost: {
      currency: 'USD',
      estimated: '4.312500',
      estimated_label: 'Estimativa pela tabela de preços do sistema (não é a fatura)',
      unpriced: 0,
      per_delivered: '0.062500',
      per_reply: '0.331731',
      per_interest: '0.479167',
      actual: null,
      actual_status: 'pending_d9',
      billable_reported: 0,
    },
    ...overrides,
  }
}
