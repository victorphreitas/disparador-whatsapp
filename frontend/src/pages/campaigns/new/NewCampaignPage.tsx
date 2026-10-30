import { History, LoaderCircle } from 'lucide-react'
import { useEffect, useMemo, useReducer, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { useCampaign, useCancelCampaign } from '@/api/campaigns'
import { PageHeader } from '@/components/PageHeader'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

import { CampaignFileStep } from './steps/CampaignFileStep'
import { MappingStep } from './steps/MappingStep'
import { ReviewStep } from './steps/ReviewStep'
import { canEnterStep, initialWizardState, wizardReducer, type WizardSnapshot } from './wizardReducer'
import { clearWizard, loadWizard, saveWizard } from './wizardStorage'
import { WizardStepper } from './WizardStepper'

/** Só leitura ao montar: retomar ou descartar é sempre um clique do usuário. */
function ResumeBanner({
  snapshot,
  onResume,
  onDiscard,
}: {
  snapshot: WizardSnapshot
  onResume: () => void
  onDiscard: () => void
}) {
  const navigate = useNavigate()
  const campaign = useCampaign(snapshot.campaignId)
  const cancel = useCancelCampaign()
  const status = campaign.data?.status

  // A campanha saiu de rascunho em outra aba: o que fica guardado não vale mais.
  useEffect(() => {
    if (status && status !== 'draft') {
      clearWizard()
      navigate(`/campanhas/${campaign.data?.id}`, { replace: true })
    }
  }, [status, campaign.data?.id, navigate])

  if (campaign.isError) {
    return (
      <Alert variant="destructive">
        <AlertTitle>Não foi possível retomar a campanha</AlertTitle>
        <AlertDescription>
          {campaign.error.message}
          <Button variant="outline" size="sm" className="mt-2" onClick={onDiscard}>
            Começar outra
          </Button>
        </AlertDescription>
      </Alert>
    )
  }
  if (status !== 'draft') return null

  return (
    <Alert>
      <History aria-hidden />
      <AlertTitle>Você tem uma campanha em andamento: {campaign.data?.name}</AlertTitle>
      <AlertDescription>
        <div className="mt-2 flex gap-2">
          <Button size="sm" onClick={onResume}>
            Continuar
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={cancel.isPending}
            onClick={() => {
              if (snapshot.campaignId !== null) {
                cancel.mutate(snapshot.campaignId, { onSuccess: onDiscard })
              }
            }}
          >
            {cancel.isPending && <LoaderCircle className="animate-spin" aria-hidden />}
            Descartar
          </Button>
        </div>
      </AlertDescription>
    </Alert>
  )
}

export function NewCampaignPage() {
  const [state, dispatch] = useReducer(wizardReducer, undefined, initialWizardState)
  const [pending, setPending] = useState(loadWizard)

  useEffect(() => {
    if (!pending) saveWizard(state)
  }, [pending, state])

  const canEnter = useMemo(
    () => (step: Parameters<typeof canEnterStep>[1]) => canEnterStep(state, step),
    [state],
  )

  return (
    <>
      <PageHeader title="Nova campanha" description="Do CSV ao disparo, com preview e confirmação." />
      <div className="rise mt-6 space-y-5" style={{ animationDelay: '80ms' }}>
        {pending && (
          <ResumeBanner
            snapshot={pending}
            onResume={() => {
              dispatch({ type: 'RESTORE', snapshot: pending })
              setPending(null)
            }}
            onDiscard={() => {
              clearWizard()
              setPending(null)
            }}
          />
        )}
        <WizardStepper
          current={state.step}
          canEnter={canEnter}
          onSelect={(step) => dispatch({ type: 'GO_TO', step })}
        />
        {state.step === 1 && (
          <CampaignFileStep key={state.campaignId ?? 'nova'} state={state} dispatch={dispatch} />
        )}
        {state.step === 2 && <MappingStep state={state} dispatch={dispatch} />}
        {state.step === 3 && <ReviewStep />}
      </div>
    </>
  )
}
