import { CAMPAIGN_STATUS_BADGES, campaignStatusBadge } from './labels'

describe('campaignStatusBadge', () => {
  it.each(Object.keys(CAMPAIGN_STATUS_BADGES))('%s usa o selo conhecido', (status) => {
    expect(campaignStatusBadge(status)).toBe(CAMPAIGN_STATUS_BADGES[status as keyof typeof CAMPAIGN_STATUS_BADGES])
  })

  it('status desconhecido aparece pelo código, sem quebrar', () => {
    expect(campaignStatusBadge('archived').label).toBe('Status não reconhecido (archived)')
  })
})
