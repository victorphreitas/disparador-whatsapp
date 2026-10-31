import { ArrowLeft } from 'lucide-react'
import type { Dispatch } from 'react'

import { useCampaign } from '@/api/campaigns'
import { ListError, ListSkeleton } from '@/components/ListStates'
import { Button } from '@/components/ui/button'

import { toServerCampaign } from '../campaignDetails'
import { ConfigReview } from '../review/ConfigReview'
import { RecipientPreview } from '../review/RecipientPreview'
import type { WizardAction, WizardState } from '../wizardReducer'

export function ReviewStep({
  state,
  dispatch,
}: {
  state: WizardState
  dispatch: Dispatch<WizardAction>
}) {
  const campaign = useCampaign(state.campaignId)

  return (
    <section aria-label="Revisão e disparo" className="space-y-4">
      {campaign.isPending && <ListSkeleton />}
      {campaign.isError && <ListError error={campaign.error} onRetry={() => campaign.refetch()} />}
      {campaign.data && (
        <>
          <ConfigReview
            campaign={toServerCampaign(campaign.data)}
            state={state}
            dispatch={dispatch}
          />
          <RecipientPreview campaignId={campaign.data.id} total={campaign.data.counts.draft ?? 0} />
        </>
      )}
      <p className="text-sm text-muted-foreground">
        Nenhuma mensagem foi enviada. Custo, agendamento e disparo ainda não estão disponíveis nesta
        etapa.
      </p>
      <Button variant="outline" onClick={() => dispatch({ type: 'GO_TO', step: 2 })}>
        <ArrowLeft aria-hidden />
        Voltar
      </Button>
    </section>
  )
}
