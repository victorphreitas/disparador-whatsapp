import { CircleAlert, TriangleAlert } from 'lucide-react'
import { Link } from 'react-router-dom'

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

import { recipientsReview, type WizardState } from './wizardReducer'

export function InterruptedNotice({ state }: { state: WizardState }) {
  return (
    <Alert variant="destructive">
      <CircleAlert aria-hidden />
      <AlertTitle>Esta campanha não pode mais ser editada</AlertTitle>
      <AlertDescription>
        <p>
          {state.notice?.action === 'stop'
            ? state.notice.message
            : state.startGuard === 'ready'
              ? 'Ela saiu de rascunho, talvez em outra aba.'
              : 'A resposta do início não chegou, mas ela já saiu de rascunho. Nada foi repetido.'}
        </p>
        <Link to={`/campanhas/${state.campaignId}`} className="underline">
          Abrir a campanha
        </Link>
      </AlertDescription>
    </Alert>
  )
}

/** Avisos que valem em qualquer etapa. Os dados continuam na tela: só o avanço fica impedido. */
export function ReviewNotices({ state, onVerify }: { state: WizardState; onVerify: () => void }) {
  const { notice, uploading, startGuard } = state
  if (notice) {
    return (
      <Alert>
        <TriangleAlert aria-hidden />
        <AlertTitle>{notice.title}</AlertTitle>
        <AlertDescription>
          <p>{notice.message}</p>
          {notice.hint && <p>{notice.hint}</p>}
          {startGuard === 'unverified' && (
            <Button variant="outline" size="sm" className="mt-2" onClick={onVerify}>
              Verificar de novo
            </Button>
          )}
        </AlertDescription>
      </Alert>
    )
  }
  if (recipientsReview(state) === 'changed' && !uploading) {
    return (
      <Alert>
        <TriangleAlert aria-hidden />
        <AlertTitle>A lista de destinatários mudou</AlertTitle>
        <AlertDescription>
          <p>Ela foi alterada depois da sua validação, talvez em outra aba.</p>
          <p>O relatório anterior não vale mais. Valide os destinatários de novo para continuar.</p>
        </AlertDescription>
      </Alert>
    )
  }
  return null
}
