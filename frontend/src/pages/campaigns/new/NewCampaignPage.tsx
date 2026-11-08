import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

import { type Campaign, useCampaign } from '@/api/campaigns'
import { useAuth } from '@/auth/useAuth'
import { PageHeader } from '@/components/PageHeader'
import { formatDateTime } from '@/lib/format'

import { toServerCampaign } from './campaignDetails'
import { ResumeChoice } from './ResumeChoice'
import { InterruptedNotice, ReviewNotices } from './ReviewNotices'
import { CampaignFileStep } from './steps/CampaignFileStep'
import { MappingStep } from './steps/MappingStep'
import { type SectionId } from './sectionFocus'
import { ReviewStep } from './steps/ReviewStep'
import { useStartRecovery } from './useStartRecovery'
import {
  canEnterStep,
  initialWizardState,
  isInterrupted,
  restoreCreation,
  type WizardSnapshot,
  wizardReducer,
} from './wizardReducer'
import { clearWizard, loadWizard, saveWizard } from './wizardStorage'
import { WizardStepper } from './WizardStepper'

/** Criação em aberto volta direto ao formulário: sem campanha conhecida, não há o que escolher. */
const isOpenCreation = (snapshot: WizardSnapshot | null) => snapshot?.campaignId === null

/** A conta faz parte da identidade do assistente: outra conta nunca herda este estado. */
export function NewCampaignPage() {
  const { user } = useAuth()
  return user && <CampaignWizard key={user.id} userId={user.id} />
}

function CampaignWizard({ userId }: { userId: number }) {
  const [stored] = useState(() => loadWizard(userId))
  const [state, dispatch] = useReducer(wizardReducer, undefined, () =>
    stored && isOpenCreation(stored) ? restoreCreation(stored) : initialWizardState(),
  )
  const [pending, setPending] = useState(isOpenCreation(stored) ? null : stored)
  /** Sobe ao descartar uma tentativa: a Tela 1 volta do zero, inclusive o erro e o arquivo. */
  const [attempt, setAttempt] = useState(0)
  /** Campo ou seção que o "Alterar" da revisão pediu: a etapa foca ao montar. Só da tela, não é salvo. */
  const [focusTarget, setFocusTarget] = useState<SectionId | null>(null)
  const clearFocusTarget = useCallback(() => setFocusTarget(null), [])

  const interrupted = isInterrupted(state)
  const { verify } = useStartRecovery(state.campaignId, dispatch)
  const navigate = useNavigate()

  /** A sessão vale até o assistente acabar. A navegação desmonta a página no mesmo render. */
  const leave = (path: string) => {
    clearWizard()
    navigate(path, { replace: true })
  }

  /** Só esquece neste navegador: sem id confirmado, não há campanha que se possa cancelar. */
  const discardCreation = () => {
    clearWizard()
    dispatch({ type: 'RESET' })
    setAttempt((current) => current + 1)
    toast.info('Tentativa descartada. Confira em Campanhas se um rascunho chegou a ser criado.')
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
    else saveWizard(userId, state)
  }, [pending, interrupted, state, userId])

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

  useEffect(() => {
    if (attempt > 0) wizard.current?.focus()
  }, [attempt])

  // A tela que originou a ação pode ter sumido: o foco acompanha o aviso, no topo do assistente. O clique
  // costuma vir do fim da página, e o foco sozinho deixa o aviso atrás do cabeçalho fixo.
  useEffect(() => {
    if (!state.notice && !interrupted) return
    wizard.current?.focus({ preventScroll: true })
    wizard.current?.scrollIntoView({ block: 'start' })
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
          <div ref={wizard} tabIndex={-1} className="scroll-mt-20 outline-none">
            <InterruptedNotice state={state} />
          </div>
        ) : (
          <div ref={wizard} tabIndex={-1} className="scroll-mt-20 space-y-5 outline-none">
            <WizardStepper
              current={state.step}
              canEnter={canEnter}
              onSelect={(step) => dispatch({ type: 'GO_TO', step })}
            />
            <ReviewNotices state={state} onVerify={() => void verify()} />
            {state.step === 1 && (
              <CampaignFileStep
                key={`${state.campaignId ?? 'nova'}:${attempt}`}
                state={state}
                dispatch={dispatch}
                userId={userId}
                onDiscardCreation={discardCreation}
                focusTarget={focusTarget}
                onFocused={clearFocusTarget}
              />
            )}
            {state.step === 2 && (
              <MappingStep
                state={state}
                dispatch={dispatch}
                focusTarget={focusTarget}
                onFocused={clearFocusTarget}
              />
            )}
            {state.step === 3 && (
              <ReviewStep
                state={state}
                dispatch={dispatch}
                onStarted={handleStarted}
                onDiscarded={() => leave('/campanhas')}
                onEdit={(step, target) => {
                  setFocusTarget(target ?? null)
                  dispatch({ type: 'GO_TO', step })
                }}
              />
            )}
          </div>
        )}
      </div>
    </>
  )
}
