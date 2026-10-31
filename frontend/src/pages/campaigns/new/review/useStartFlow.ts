import { useQueryClient } from '@tanstack/react-query'
import { type Dispatch, useRef, useState } from 'react'

import { type Campaign, fetchCampaignNow, useStartCampaign } from '@/api/campaigns'

import { toServerCampaign } from '../campaignDetails'
import { useStartRecovery } from '../useStartRecovery'
import type { WizardAction, WizardState } from '../wizardReducer'
import { checkSchedule } from './startChecks'

type Check = 'checking' | 'done' | 'failed'

/**
 * Abrir o diálogo confere a campanha e refaz a estimativa; só o clique na confirmação chama o start.
 * As versões enviadas são as revisadas, nunca as do último GET: se forem diferentes, nem há botão.
 */
export function useStartFlow({
  state,
  dispatch,
  refreshEstimate,
  blocked,
  onStarted,
}: {
  state: WizardState
  dispatch: Dispatch<WizardAction>
  refreshEstimate: () => Promise<unknown>
  blocked: boolean
  onStarted: (campaign: Campaign) => void
}) {
  const queryClient = useQueryClient()
  const start = useStartCampaign()
  const { handleStartError } = useStartRecovery(state.campaignId, dispatch)
  const [open, setOpen] = useState(false)
  const [check, setCheck] = useState<Check>('checking')
  // Dois cliques no mesmo instante chegam aqui antes de `isPending` desabilitar o botão.
  const starting = useRef(false)
  const { campaignId, reviewedRecipientsVersion, reviewedConfigVersion } = state

  const openDialog = async () => {
    if (campaignId === null) return
    setCheck('checking')
    setOpen(true)
    try {
      const campaign = await fetchCampaignNow(queryClient, campaignId)
      dispatch({ type: 'SERVER_SEEN', campaign: toServerCampaign(campaign) })
      await refreshEstimate()
      setCheck('done')
    } catch {
      setCheck('failed')
    }
  }

  const confirm = async () => {
    if (starting.current || blocked || check !== 'done') return
    if (campaignId === null || reviewedRecipientsVersion === null) return
    if (reviewedConfigVersion === null) return
    // O relógio andou desde que o diálogo abriu: a API recusaria, e a mensagem certa fica no campo.
    const schedule = checkSchedule(state.schedule)
    if (schedule.message) {
      setOpen(false)
      dispatch({
        type: 'RECOVER',
        recovery: { action: 'schedule', title: 'Horário', message: schedule.message },
      })
      return
    }
    starting.current = true
    try {
      const campaign = await start.mutateAsync({
        campaignId,
        expectedRecipientsVersion: reviewedRecipientsVersion,
        expectedConfigVersion: reviewedConfigVersion,
        scheduledAt: schedule.scheduledAt,
      })
      onStarted(campaign)
    } catch (cause) {
      setOpen(false)
      await handleStartError(cause)
      starting.current = false
    }
  }

  return {
    open,
    check,
    starting: start.isPending,
    openDialog: () => void openDialog(),
    closeDialog: () => {
      if (!starting.current) setOpen(false)
    },
    confirm: () => void confirm(),
  }
}
