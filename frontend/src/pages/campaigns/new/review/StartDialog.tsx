import { CircleAlert, LoaderCircle } from 'lucide-react'
import { type FormEvent, useState } from 'react'

import type { Campaign, Estimate } from '@/api/campaigns'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { formatDateTime, formatUSD } from '@/lib/format'

import type { ServerCampaign } from '../wizardReducer'
import { ConfigValues } from './ConfigReview'
import { NOT_INSTANT } from './ScheduleField'
import { isNameConfirmed } from './startChecks'

const messages = (count: number) =>
  `${count.toLocaleString('pt-BR')} ${count === 1 ? 'mensagem' : 'mensagens'}`

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd>{value}</dd>
    </div>
  )
}

export function StartDialog({
  campaign,
  server,
  estimate,
  templates,
  replyable = null,
  scheduledAt,
  reason,
  checking,
  starting,
  onConfirm,
  onClose,
  onCloseAutoFocus,
}: {
  campaign: Campaign
  server: ServerCampaign
  estimate: Estimate | undefined
  templates: string
  /** Índices com resposta rápida, quando os templates foram identificados. */
  replyable?: ReadonlySet<string> | null
  scheduledAt: string | undefined
  /** Por que não pode confirmar agora; null libera. */
  reason: string | null
  checking: boolean
  starting: boolean
  onConfirm: () => void
  onClose: () => void
  /** Sem DialogTrigger, o Radix não sabe para onde devolver o foco. */
  onCloseAutoFocus: (event: Event) => void
}) {
  const [typed, setTyped] = useState('')
  const count = estimate?.valid ?? 0
  const action = scheduledAt ? 'Agendar' : 'Disparar'
  const canConfirm = !reason && !checking && !starting && isNameConfirmed(typed, campaign.name)
  // Só resposta rápida descadastra pelo botão. Sem identificar os templates, vale o aviso de sempre.
  const optOut = Object.entries(server.outcomes).some(
    ([index, outcome]) => outcome === 'opt_out' && (replyable === null || replyable.has(index)),
  )

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (canConfirm) onConfirm()
  }

  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent
        className="max-h-[90dvh] overflow-y-auto sm:max-w-xl"
        // Focar o campo rolaria o resumo para fora da tela e abriria o teclado do celular.
        onOpenAutoFocus={(event) => {
          event.preventDefault()
          ;(event.currentTarget as HTMLElement).focus()
        }}
        onCloseAutoFocus={onCloseAutoFocus}
      >
        <DialogHeader>
          <DialogTitle>{scheduledAt ? 'Agendar a campanha' : 'Iniciar a campanha'}</DialogTitle>
          <DialogDescription>
            Confira o que vai sair. Depois de confirmar, a campanha deixa de ser um rascunho.
          </DialogDescription>
        </DialogHeader>

        {campaign.wa_provider === 'mock' && (
          <p className="rounded-md bg-amber-100 px-3 py-2 text-sm font-medium text-amber-900">
            SIMULAÇÃO — Nenhuma mensagem real será enviada.
          </p>
        )}

        <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
          <Row label="Campanha" value={campaign.name} />
          <Row label="Destinatários válidos" value={count.toLocaleString('pt-BR')} />
          <Row label="Templates" value={templates} />
          <Row
            label="Início"
            value={
              scheduledAt
                ? `${formatDateTime(scheduledAt)}, horário de São Paulo`
                : 'Agora, ao confirmar'
            }
          />
          <Row
            label="Custo estimado"
            value={
              estimate
                ? `${formatUSD(Number(estimate.cost_usd_expected))}, no máximo ${formatUSD(Number(estimate.cost_usd_max))}`
                : '—'
            }
          />
        </dl>
        <ConfigValues details={server.details} outcomes={server.outcomes} replyable={replyable} />
        {optOut && (
          <p className="text-sm">Quem tocar em um botão com desfecho Opt-out é descadastrado.</p>
        )}
        <p className="text-sm text-muted-foreground">{NOT_INSTANT}</p>

        {reason && !checking && !starting && (
          <Alert variant="destructive">
            <CircleAlert aria-hidden />
            <AlertTitle>Não é possível confirmar agora</AlertTitle>
            <AlertDescription>{reason}</AlertDescription>
          </Alert>
        )}

        <form onSubmit={submit} className="space-y-4">
          <div className="space-y-1">
            <Label htmlFor="start-confirm-name">
              Digite o nome da campanha para confirmar: {campaign.name}
            </Label>
            <Input
              id="start-confirm-name"
              autoComplete="off"
              value={typed}
              disabled={starting}
              onChange={(event) => setTyped(event.target.value)}
            />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={starting} onClick={onClose}>
              Cancelar
            </Button>
            <Button type="submit" disabled={!canConfirm}>
              {(starting || checking) && <LoaderCircle className="animate-spin" aria-hidden />}
              {action} {messages(count)}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
