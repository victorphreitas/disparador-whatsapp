import type { SuppressionReason } from '@/api/contacts'

export const SUPPRESSION_REASONS: Record<SuppressionReason, string> = {
  manual: 'Manual',
  opt_out: 'Opt-out',
  marketing_opt_out: 'Opt-out de marketing',
  undeliverable: 'Não entregável',
}
