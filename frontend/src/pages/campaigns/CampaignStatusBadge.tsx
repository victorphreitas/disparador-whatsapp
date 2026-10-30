import type { CampaignStatus } from '@/api/campaigns'
import { Badge } from '@/components/ui/badge'

import { CAMPAIGN_STATUS_BADGES } from './labels'

export function CampaignStatusBadge({ status }: { status: CampaignStatus }) {
  const { label, className } = CAMPAIGN_STATUS_BADGES[status]
  return <Badge className={className}>{label}</Badge>
}
