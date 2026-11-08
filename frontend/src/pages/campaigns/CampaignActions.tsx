import { useQueryClient } from '@tanstack/react-query'
import { Ban, CircleAlert, Pause, Play } from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { toast } from 'sonner'

import {
  type Campaign,
  campaignKey,
  useCancelCampaign,
  usePauseCampaign,
  useResumeCampaign,
} from '@/api/campaigns'
import { ANALYST_ROLES } from '@/auth/roles'
import { useHasRole } from '@/auth/useAuth'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { formatDateTime } from '@/lib/format'

import { countOf, sendRateLabel, sendWindowLabel, startsLater } from './campaignConfig'
import {
  type ActionImpact,
  actionImpact,
  availableActions,
  type CampaignAction,
  classifyActionError,
} from './campaignControls'

const DIALOG: Record<CampaignAction, { title: string; label: string; cancelLabel: string }> = {
  pause: { title: 'Pausar a campanha?', label: 'Pausar', cancelLabel: 'Voltar' },
  resume: { title: 'Retomar a campanha?', label: 'Retomar', cancelLabel: 'Voltar' },
  cancel: { title: 'Cancelar a campanha?', label: 'Cancelar campanha', cancelLabel: 'Manter campanha' },
}

const VERB: Record<CampaignAction, string> = { pause: 'pausar', resume: 'retomar', cancel: 'cancelar' }

function description(action: CampaignAction, campaign: Campaign): string {
  switch (action) {
    case 'pause':
      return campaign.status === 'scheduled'
        ? 'A campanha agendada não começa enquanto estiver pausada. Nenhuma mensagem nova é autorizada até você retomar.'
        : 'Nenhuma mensagem nova é autorizada ao provedor até você retomar.'
    case 'resume':
      return 'As mensagens pendentes voltam a poder sair, sempre sujeitas às mesmas regras de antes.'
    case 'cancel':
      return 'O cancelamento não pode ser desfeito: uma campanha cancelada não pode ser retomada.'
  }
}

/** Efeitos reais de cada ação, com as contagens do último retorno da API. */
function effects(action: CampaignAction, campaign: Campaign, impact: ActionImpact): string[] {
  const { pending, sending, accepted, draft } = impact
  const inFlight = (by: string) =>
    sending > 0
      ? `${countOf(sending, 'mensagem está', 'mensagens estão')} em envio agora: um pedido já autorizado ao provedor não é interrompido ${by} e pode terminar aceito.`
      : null
  switch (action) {
    case 'pause':
      return [
        inFlight('pela pausa') ??
          'Um pedido que já foi autorizado ao provedor não é interrompido pela pausa e pode terminar aceito.',
        ...(pending > 0
          ? [`${countOf(pending, 'pendente fica', 'pendentes ficam')} (na fila ou adiadas) aguardando a retomada.`]
          : []),
        ...(accepted > 0
          ? [`${countOf(accepted, 'mensagem já aceita', 'mensagens já aceitas')} pelo provedor não ${accepted === 1 ? 'muda' : 'mudam'}: confirmações de entrega e leitura continuam chegando.`]
          : []),
      ]
    case 'resume':
      return [
        ...(startsLater(campaign)
          ? [`O início agendado continua valendo: nada sai antes de ${formatDateTime(campaign.scheduled_at)}.`]
          : []),
        ...(pending > 0
          ? [`${countOf(pending, 'pendente volta', 'pendentes voltam')} a poder sair. As adiadas mantêm a própria data de nova tentativa.`]
          : []),
        `Ritmo de ${sendRateLabel(campaign)}, só dentro do horário permitido (${sendWindowLabel(campaign)}) de cada dia, respeitando o limite diário de contatos e o teto de orçamento.`,
        ...(campaign.pause_reason
          ? [`Motivo da pausa: “${campaign.pause_reason}”. Se ele não foi resolvido, o sistema pode pausar a campanha de novo.`]
          : []),
      ]
    case 'cancel':
      return [
        ...(campaign.status === 'draft'
          ? [`Nenhuma mensagem foi enviada. O rascunho${draft > 0 ? `, com ${countOf(draft, 'destinatário válido', 'destinatários válidos')},` : ''} deixa de poder ser iniciado.`]
          : []),
        ...(pending > 0
          ? [`${countOf(pending, 'pendente', 'pendentes')} (na fila ou adiadas) ${pending === 1 ? 'será cancelada e não será enviada' : 'serão canceladas e não serão enviadas'}.`]
          : []),
        ...(sending > 0 ? [inFlight('pelo cancelamento') as string] : []),
        ...(accepted > 0
          ? [`${countOf(accepted, 'mensagem já aceita', 'mensagens já aceitas')} pelo provedor não ${accepted === 1 ? 'pode ser cancelada e ainda pode' : 'podem ser canceladas e ainda podem'} ser entregue${accepted === 1 ? '' : 's'} e lida${accepted === 1 ? '' : 's'}.`]
          : []),
      ]
  }
}

function successMessage(action: CampaignAction, updated: Campaign): string {
  switch (action) {
    case 'pause':
      return 'Campanha pausada. Nenhuma mensagem nova sai até você retomar.'
    case 'resume':
      return startsLater(updated)
        ? `Campanha retomada. O envio começa no início agendado, ${formatDateTime(updated.scheduled_at)}.`
        : 'Campanha retomada. As pendentes voltam a sair dentro do horário permitido.'
    case 'cancel': {
      const sending = updated.counts?.sending ?? 0
      return sending > 0
        ? `Campanha cancelada. ${countOf(sending, 'envio em andamento ainda pode', 'envios em andamento ainda podem')} terminar aceito${sending === 1 ? '' : 's'}.`
        : 'Campanha cancelada. As pendentes não serão enviadas.'
    }
  }
}

function Effects({ items, error }: { items: string[]; error: string | null }): ReactNode {
  return (
    <div className="space-y-3 text-sm">
      <ul aria-label="O que acontece" className="list-disc space-y-1 pl-5">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">
        Contagens do último retorno do servidor; podem mudar até a confirmação.
      </p>
      {error && (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
    </div>
  )
}

export function CampaignActions({ campaign }: { campaign: Campaign }) {
  const canAct = useHasRole(ANALYST_ROLES)
  const queryClient = useQueryClient()
  const [confirming, setConfirming] = useState<CampaignAction | null>(null)
  const [error, setError] = useState<string | null>(null)
  // A tela mostra o erro de cada ação: sem toast global duplicado.
  const pause = usePauseCampaign({ silent: true })
  const resume = useResumeCampaign({ silent: true })
  const cancel = useCancelCampaign({ silent: true })
  const mutations = { pause, resume, cancel }

  const available = availableActions(campaign.status)
  if (available.length === 0) return null
  if (!canAct) {
    return (
      <p className="max-w-56 text-xs text-muted-foreground">
        Seu perfil acompanha a campanha, mas não pode pausar, retomar ou cancelar.
      </p>
    )
  }

  const busy = Object.values(mutations).some((mutation) => mutation.isPending)
  // O estado vem do servidor: se ele mudou com o diálogo aberto, a ação some e o diálogo fecha.
  const open = confirming !== null && available.includes(confirming)
  const refresh = () => void queryClient.invalidateQueries({ queryKey: campaignKey(campaign.id) })

  const close = () => {
    if (busy) return
    setConfirming(null)
    setError(null)
  }

  const openDialog = (action: CampaignAction) => {
    setError(null)
    setConfirming(action)
  }

  const handleConfirm = () => {
    if (!confirming) return
    const action = confirming
    setError(null)
    mutations[action].mutate(campaign.id, {
      onSuccess: (updated) => {
        toast.success(successMessage(action, updated))
        setConfirming(null)
      },
      onError: (cause) => {
        const failure = classifyActionError(cause)
        refresh()
        if (failure.kind === 'unknown') {
          // Sem resposta, não se sabe se o servidor aplicou: a tela relê o estado antes de outra tentativa.
          setError(
            `Não foi possível ${VERB[action]} a campanha: ${failure.message} O estado foi relido; confira antes de tentar de novo.`,
          )
          return
        }
        setConfirming(null)
        toast.error(
          failure.kind === 'conflict'
            ? `A campanha mudou de estado e a ação não foi aplicada: ${failure.message} A tela mostra o estado atual.`
            : failure.message,
        )
      },
    })
  }

  const text = confirming ? DIALOG[confirming] : null

  return (
    <div className="flex gap-2">
      {available.includes('pause') && (
        <Button variant="outline" disabled={busy} onClick={() => openDialog('pause')}>
          <Pause aria-hidden />
          Pausar
        </Button>
      )}
      {available.includes('resume') && (
        <Button disabled={busy} onClick={() => openDialog('resume')}>
          <Play aria-hidden />
          Retomar
        </Button>
      )}
      {available.includes('cancel') && (
        <Button variant="outline" disabled={busy} onClick={() => openDialog('cancel')}>
          <Ban aria-hidden />
          Cancelar
        </Button>
      )}

      <ConfirmDialog
        open={open}
        onOpenChange={(next) => !next && close()}
        title={text?.title ?? ''}
        description={confirming ? description(confirming, campaign) : ''}
        confirmLabel={text?.label ?? ''}
        cancelLabel={text?.cancelLabel}
        confirmVariant={confirming === 'resume' ? 'default' : 'destructive'}
        pending={busy}
        onConfirm={handleConfirm}
      >
        {confirming && (
          <Effects items={effects(confirming, campaign, actionImpact(campaign))} error={error} />
        )}
      </ConfirmDialog>
    </div>
  )
}
