import { CircleAlert } from 'lucide-react'
import { type ReactNode, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { type Campaign, useCampaign, useCancelCampaign } from '@/api/campaigns'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { ListSkeleton } from '@/components/ListStates'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

import type { WizardSnapshot } from './wizardReducer'
import { clearWizard } from './wizardStorage'

function ChoiceCard({
  title,
  action,
  children,
}: {
  title: string
  action: ReactNode
  children: ReactNode
}) {
  return (
    <div className="flex flex-col gap-3 rounded-lg border bg-card p-4">
      <h3 className="font-medium">{title}</h3>
      <div className="flex-1 space-y-1 text-sm text-muted-foreground">{children}</div>
      {action}
    </div>
  )
}

/** Só leitura ao montar: retomar ou descartar é sempre um clique do usuário. */
export function ResumeChoice({
  snapshot,
  onResume,
  onStartNew,
}: {
  snapshot: WizardSnapshot
  onResume: (campaign: Campaign) => void
  onStartNew: () => void
}) {
  const navigate = useNavigate()
  const campaign = useCampaign(snapshot.campaignId)
  const cancel = useCancelCampaign()
  const [confirming, setConfirming] = useState(false)
  const status = campaign.data?.status
  const label = `"${campaign.data?.name}" (#${snapshot.campaignId})`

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
        <CircleAlert aria-hidden />
        <AlertTitle>Não foi possível retomar a campanha</AlertTitle>
        <AlertDescription>
          <p>{campaign.error.message}</p>
          <p>
            Descartar apaga o rascunho guardado neste navegador. A campanha em si não é cancelada.
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            <Button size="sm" onClick={() => void campaign.refetch()}>
              Tentar de novo
            </Button>
            <Button variant="outline" size="sm" onClick={onStartNew}>
              Descartar e criar nova campanha
            </Button>
          </div>
        </AlertDescription>
      </Alert>
    )
  }
  if (status !== 'draft') return <ListSkeleton />
  const current = campaign.data

  const startNew = () => {
    if (snapshot.campaignId === null) return
    cancel.mutate(snapshot.campaignId, {
      onSuccess: onStartNew,
      onSettled: () => setConfirming(false),
    })
  }

  return (
    <section aria-labelledby="resume-choice" className="space-y-4">
      <div>
        <h2 id="resume-choice" className="font-medium">
          Você tem uma campanha em rascunho: {label}
        </h2>
        <p className="text-sm text-muted-foreground">Escolha como quer seguir.</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <ChoiceCard
          title="Retomar campanha existente"
          action={<Button onClick={() => onResume(current)}>Retomar campanha</Button>}
        >
          <p>Os dados e o mapeamento continuam como estavam.</p>
          <p>O arquivo CSV não fica salvo: você precisa escolhê-lo de novo.</p>
        </ChoiceCard>
        <ChoiceCard
          title="Criar nova campanha"
          action={
            <Button variant="outline" onClick={() => setConfirming(true)}>
              Criar nova campanha
            </Button>
          }
        >
          <p>Começa do zero, com o formulário vazio.</p>
          <p>O rascunho atual é cancelado e o mapeamento é descartado.</p>
        </ChoiceCard>
      </div>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="Cancelar o rascunho e criar outra campanha?"
        description={`O rascunho ${label} será cancelado e não poderá ser retomado. O mapeamento é descartado. Contatos e consentimento não mudam.`}
        cancelLabel="Manter rascunho"
        confirmLabel="Cancelar rascunho e criar nova"
        pending={cancel.isPending}
        onConfirm={startNew}
      />
    </section>
  )
}
