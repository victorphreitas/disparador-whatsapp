import { useQueryClient } from '@tanstack/react-query'
import { type Dispatch, useCallback, useRef } from 'react'

import { type Campaign, fetchCampaignNow, usePatchCampaign } from '@/api/campaigns'

import { toServerCampaign } from './campaignDetails'
import { pendingConfigChanges, type WizardAction, type WizardState } from './wizardReducer'
import { isCampaignNotDraft, isConfigConflict, recoveryFor } from './wizardRecovery'

/** Decisões sobre uma configuração mais nova no servidor. Nada aqui grava sem um clique. */
export function useConfigResolution(state: WizardState, dispatch: Dispatch<WizardAction>) {
  const queryClient = useQueryClient()
  const patch = usePatchCampaign()
  const keeping = useRef(false)
  const { campaignId, server } = state

  /** Devolve true se a recusa era um conflito: a tela passa a mostrar os valores novos para decidir. */
  const handleConflict = useCallback(
    async (cause: unknown): Promise<boolean> => {
      if (isCampaignNotDraft(cause)) dispatch({ type: 'RECOVER', recovery: recoveryFor(cause) })
      if (!isConfigConflict(cause) || campaignId === null) return false
      try {
        const campaign = await fetchCampaignNow(queryClient, campaignId)
        dispatch({ type: 'SERVER_SEEN', campaign: toServerCampaign(campaign) })
        return true
      } catch {
        return false
      }
    },
    [campaignId, dispatch, queryClient],
  )

  const discard = () => {
    if (server) dispatch({ type: 'CONFIG_DISCARDED', campaign: server })
  }

  /** Grava sobre a versão que está na tela: se ela mudou, o 409 leva a uma nova decisão. */
  const keep = async (): Promise<Campaign | null> => {
    if (campaignId === null || !server || keeping.current) return null
    keeping.current = true
    try {
      const saved = await patch.mutateAsync({
        campaignId,
        body: { ...pendingConfigChanges(state), expected_config_version: server.configVersion },
      })
      dispatch({ type: 'CONFIG_KEPT', campaign: toServerCampaign(saved) })
      return saved
    } catch (cause) {
      await handleConflict(cause)
      return null
    } finally {
      keeping.current = false
    }
  }

  return { keep, discard, handleConflict, keeping: patch.isPending, error: patch.error }
}

export type ConfigResolution = ReturnType<typeof useConfigResolution>
