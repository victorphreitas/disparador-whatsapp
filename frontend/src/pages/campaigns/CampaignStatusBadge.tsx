import type { CampaignStatus } from '@/api/campaigns'
import { Badge } from '@/components/ui/badge'

import { campaignStatusBadge } from './labels'

export function CampaignStatusBadge({ status }: { status: CampaignStatus }) {
  const { label, className } = campaignStatusBadge(status)
  return <Badge className={className}>{label}</Badge>
}
