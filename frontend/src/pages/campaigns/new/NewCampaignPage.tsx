import { useEffect, useMemo, useReducer, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

import { type Campaign, useCampaign } from '@/api/campaigns'
import { PageHeader } from '@/components/PageHeader'
import { formatDateTime } from '@/lib/format'

import { toServerCampaign } from './campaignDetails'
import { ResumeChoice } from './ResumeChoice'
import { InterruptedNotice, ReviewNotices } from './ReviewNotices'
import { CampaignFileStep } from './steps/CampaignFileStep'
import { MappingStep } from './steps/MappingStep'
import { ReviewStep } from './steps/ReviewStep'
import { useStartRecovery } from './useStartRecovery'
import { canEnterStep, initialWizardState, isInterrupted, wizardReducer } from './wizardReducer'
import { clearWizard, loadWizard, saveWizard } from './wizardStorage'
import { WizardStepper } from './WizardStepper'

export function NewCampaignPage() {
  const [state, dispatch] = useReducer(wizardReducer, undefined, initialWizardState)
  const [pending, setPending] = useState(loadWizard)

  const interrupted = isInterrupted(state)
  const { verify } = useStartRecovery(state.campaignId, dispatch)
  const navigate = useNavigate()

  /** A sessão vale até o assistente acabar. A navegação desmonta a página no mesmo render. */
  const leave = (path: string) => {
    clearWizard()
    navigate(path, { replace: true })
  }

  const handleStarted = (started: Campaign) => {
    toast.success(
      started.status === 'scheduled'
        ? `Campanha agendada para ${formatDateTime(started.scheduled_at)}, horário de São Paulo.`
        : 'Campanha iniciada. As mensagens saem no ritmo e na janela configurados.',
    )
    leave(`/campanhas/${started.id}`)
  }

  useEffect(() => {
    if (pending) return
    if (interrupted) clearWizard()
    else saveWizard(state)
  }, [pending, interrupted, state])

  // Foco, reabertura e invalidação trazem o servidor: isso compara, nunca aprova.
  const campaign = useCampaign(state.campaignId).data
  useEffect(() => {
    if (campaign) dispatch({ type: 'SERVER_SEEN', campaign: toServerCampaign(campaign) })
  }, [campaign])

  // A escolha some da tela ao ser feita: o foco de quem usa teclado segue para o assistente.
  const wizard = useRef<HTMLDivElement>(null)
  const chose = useRef(false)
  useEffect(() => {
    if (!pending && chose.current) wizard.current?.focus()
  }, [pending])

  // A tela que originou a ação pode ter sumido: o foco acompanha o aviso, no topo do assistente.
  useEffect(() => {
    if (state.notice || interrupted) wizard.current?.focus()
  }, [state.notice, interrupted])

  const canEnter = useMemo(
    () => (step: Parameters<typeof canEnterStep>[1]) => canEnterStep(state, step),
    [state],
  )

  return (
    <>
      <PageHeader title="Nova campanha" description="Do CSV ao disparo, com preview e confirmação." />
      <div className="rise mt-6 space-y-5" style={{ animationDelay: '80ms' }}>
        {pending ? (
          <ResumeChoice
            snapshot={pending}
            onResume={(current) => {
              chose.current = true
              dispatch({
                type: 'RESTORE',
                snapshot: pending,
                campaign: toServerCampaign(current),
              })
              setPending(null)
            }}
            onStartNew={() => {
              chose.current = true
              clearWizard()
              setPending(null)
            }}
          />
        ) : interrupted ? (
          <div ref={wizard} tabIndex={-1} className="outline-none">
            <InterruptedNotice state={state} />
          </div>
        ) : (
          <div ref={wizard} tabIndex={-1} className="space-y-5 outline-none">
            <WizardStepper
              current={state.step}
              canEnter={canEnter}
              onSelect={(step) => dispatch({ type: 'GO_TO', step })}
            />
            <ReviewNotices state={state} onVerify={() => void verify()} />
            {state.step === 1 && (
              <CampaignFileStep
                key={state.campaignId ?? 'nova'}
                state={state}
                dispatch={dispatch}
              />
            )}
            {state.step === 2 && <MappingStep state={state} dispatch={dispatch} />}
            {state.step === 3 && (
              <ReviewStep
                state={state}
                dispatch={dispatch}
                onStarted={handleStarted}
                onDiscarded={() => leave('/campanhas')}
              />
            )}
          </div>
        )}
      </div>
    </>
  )
}
