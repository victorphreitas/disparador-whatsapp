import { ArrowLeft, CircleAlert, Send } from 'lucide-react'
import { type Dispatch, useRef, useState } from 'react'

import {
  type Campaign,
  type OutcomeType,
  useCampaign,
  useCampaignEstimate,
  useCancelCampaign,
} from '@/api/campaigns'
import { useApprovedTemplates } from '@/api/templates'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { ListError, ListSkeleton } from '@/components/ListStates'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

import { RealSendNotice } from '../../RealSendNotice'
import { toServerCampaign } from '../campaignDetails'
import { ConfigReview } from '../review/ConfigReview'
import { CostSummary } from '../review/CostSummary'
import { RecipientPreview } from '../review/RecipientPreview'
import { ScheduleField } from '../review/ScheduleField'
import { StartDialog } from '../review/StartDialog'
import { currentSchedule, startBlockReason, templateNames } from '../review/startChecks'
import { useStartFlow } from '../review/useStartFlow'
import { SECTION_IDS, type SectionId } from '../sectionFocus'
import { inertOutcomeKeys, replyableIndices } from '../templateMapping'
import type { WizardAction, WizardState } from '../wizardReducer'

export function ReviewStep({
  state,
  dispatch,
  onStarted,
  onDiscarded,
  onEdit = (step) => dispatch({ type: 'GO_TO', step }),
}: {
  state: WizardState
  dispatch: Dispatch<WizardAction>
  onStarted: (campaign: Campaign) => void
  onDiscarded: () => void
  /** Volta a uma etapa anterior, levando o foco ao campo ou à seção indicada. */
  onEdit?: (step: 1 | 2, target?: SectionId) => void
}) {
  const { campaignId, server, csv, mapping, lastUpload } = state
  const campaign = useCampaign(campaignId)
  const estimate = useCampaignEstimate(
    campaignId,
    server && { recipients: server.recipientsVersion, config: server.configVersion },
  )
  const templates = useApprovedTemplates(campaign.data?.wa_provider)
  // Sem a lista ou sem o arquivo no modo coluna, null: nada é marcado como sem efeito.
  const replyable = templates.data ? replyableIndices(csv, mapping, templates.data) : null
  const inert = campaign.data
    ? inertOutcomeKeys(campaign.data.button_outcomes as Record<string, OutcomeType>, replyable)
    : []
  const cancel = useCancelCampaign()
  const [discarding, setDiscarding] = useState(false)
  const reviewButton = useRef<HTMLButtonElement>(null)

  const schedule = currentSchedule(state)
  const reason = startBlockReason(state, estimate, schedule)
  const flow = useStartFlow({
    state,
    dispatch,
    refreshEstimate: () => estimate.refetch({ throwOnError: true }),
    blocked: reason !== null,
    onStarted,
  })

  // Quem já recebeu o foco fica com ele: depois de uma recusa, o aviso é mais útil que o botão.
  const returnFocus = (event: Event) => {
    event.preventDefault()
    if (document.activeElement === document.body) reviewButton.current?.focus()
  }

  const discard = () => {
    if (campaignId === null) return
    // O callback de `mutate` morre com o componente, e a recarga pode trocar esta tela antes de ele rodar.
    cancel.mutateAsync(campaignId).then(onDiscarded, () => undefined)
  }

  return (
    <section aria-label="Revisão e disparo" className="space-y-4">
      {campaign.isPending && <ListSkeleton />}
      {campaign.isError && <ListError error={campaign.error} onRetry={() => campaign.refetch()} />}
      {campaign.data && (
        <>
          {inert.length > 0 && (
            <Alert>
              <CircleAlert aria-hidden />
              <AlertTitle>Desfechos sem efeito na configuração</AlertTitle>
              <AlertDescription>
                <p>
                  {inert.map((index) => `Botão ${Number(index) + 1}`).join(', ')}{' '}
                  {inert.length === 1 ? 'não é resposta rápida' : 'não são respostas rápidas'}: o clique não volta
                  como resposta, e o desfecho gravado não tem efeito. Para removê-lo, volte ao mapeamento e valide
                  os destinatários de novo.
                </p>
                <Button variant="outline" size="sm" className="mt-2" onClick={() => onEdit(2, SECTION_IDS.buttons)}>
                  Ajustar desfechos
                </Button>
              </AlertDescription>
            </Alert>
          )}
          <ConfigReview
            campaign={toServerCampaign(campaign.data)}
            state={state}
            dispatch={dispatch}
            replyable={replyable}
            onEdit={(field) =>
              field === 'buttons' ? onEdit(2, SECTION_IDS.buttons) : onEdit(1, SECTION_IDS[field])
            }
          />
          <CostSummary
            estimate={estimate.data}
            error={estimate.error}
            loading={estimate.isFetching}
            skipped={lastUpload?.result.skipped ?? 0}
            onRetry={() => void estimate.refetch()}
            onAdjust={() => onEdit(1, SECTION_IDS.budget)}
          />
          <RealSendNotice campaign={campaign.data} />
          <ScheduleField state={state} dispatch={dispatch} />
          <RecipientPreview
            campaignId={campaign.data.id}
            total={campaign.data.counts.draft ?? 0}
            onEditMessage={() => onEdit(2, SECTION_IDS.message)}
          />
        </>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => dispatch({ type: 'GO_TO', step: 2 })}>
            <ArrowLeft aria-hidden />
            Voltar
          </Button>
          <Button variant="outline" onClick={() => setDiscarding(true)}>
            Descartar
          </Button>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-3">
          {reason && (
            <p role="status" className="text-sm text-muted-foreground">
              {reason}
            </p>
          )}
          <Button ref={reviewButton} disabled={reason !== null} onClick={flow.openDialog}>
            <Send aria-hidden />
            {state.schedule.mode === 'scheduled' ? 'Revisar e agendar' : 'Revisar e disparar'}
          </Button>
        </div>
      </div>
      {flow.open && campaign.data && server && (
        <StartDialog
          campaign={campaign.data}
          server={server}
          estimate={estimate.data}
          templates={templateNames(mapping, csv, templates.data ?? [])}
          replyable={replyable}
          scheduledAt={schedule.scheduledAt}
          reason={flow.check === 'failed' ? 'Não foi possível conferir a campanha agora.' : reason}
          checking={flow.check === 'checking'}
          starting={flow.starting}
          onConfirm={flow.confirm}
          onClose={flow.closeDialog}
          onCloseAutoFocus={returnFocus}
        />
      )}
      <ConfirmDialog
        open={discarding}
        onOpenChange={setDiscarding}
        title="Descartar esta campanha?"
        description="O rascunho será cancelado e não poderá ser retomado. Nenhuma mensagem foi enviada."
        cancelLabel="Manter rascunho"
        confirmLabel="Descartar campanha"
        pending={cancel.isPending}
        onConfirm={discard}
      />
    </section>
  )
}
