import { useQueryClient } from '@tanstack/react-query'
import { type Dispatch, useCallback } from 'react'

import { fetchCampaignNow } from '@/api/campaigns'

import { toServerCampaign } from './campaignDetails'
import type { WizardAction } from './wizardReducer'
import { recoveryFor } from './wizardRecovery'

/** Só lê a campanha: repetir o start depois disso é sempre um novo clique. */
export function useStartRecovery(campaignId: number | null, dispatch: Dispatch<WizardAction>) {
  const queryClient = useQueryClient()

  const verify = useCallback(async () => {
    if (campaignId === null) return
    try {
      const campaign = await fetchCampaignNow(queryClient, campaignId)
      dispatch({ type: 'SERVER_SEEN', campaign: toServerCampaign(campaign) })
      dispatch({ type: 'START_CHECKED', draft: campaign.status === 'draft' })
    } catch {
      dispatch({ type: 'START_CHECKED', draft: false })
    }
  }, [campaignId, dispatch, queryClient])

  const handleStartError = useCallback(
    async (error: unknown) => {
      const recovery = recoveryFor(error)
      dispatch({ type: 'RECOVER', recovery })
      if (recovery.action === 'verify_start') await verify()
    },
    [dispatch, verify],
  )

  return { verify, handleStartError }
}
