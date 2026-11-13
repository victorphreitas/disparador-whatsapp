import { CalendarClock, Gauge, LoaderCircle } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { ApiError } from '@/api/client'
import { type Campaign, useChangeCampaignDeadline, useChangeCampaignRate } from '@/api/campaigns'
import { ADMIN_ROLES } from '@/auth/roles'
import { useHasRole } from '@/auth/useAuth'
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
import { nowInSaoPaulo, saoPauloLocalToIso } from '@/lib/timezone'

import { DEADLINE_EDITABLE, RATE_EDITABLE, rateCeiling, rateOptions, rateText } from './campaignConfig'

const errorText = (error: unknown, fallback: string) => (error instanceof ApiError ? error.message : fallback)

function RateDialog({ campaign, onClose }: { campaign: Campaign; onClose: () => void }) {
  const ceiling = rateCeiling(campaign)
  const current = campaign.rate_per_second === null ? null : Number(campaign.rate_per_second)
  const [rate, setRate] = useState<number | null>(null)
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string | null>(null)
  const change = useChangeCampaignRate()

  const submit = () => {
    if (rate === null) return
    change.mutate(
      { campaignId: campaign.id, body: { rate_per_second: String(rate), reason: reason.trim() || null } },
      {
        onSuccess: () => {
          toast.success(`Ritmo ajustado para ${rateText(rate)}.`)
          onClose()
        },
        onError: (err) => setError(errorText(err, 'Não foi possível ajustar o ritmo.')),
      },
    )
  }

  return (
    <DialogContent>
      <DialogHeader>
        <DialogTitle>Ajustar ritmo de envio</DialogTitle>
        <DialogDescription>
          Muda só o ritmo: público, template, orçamento e o que já foi enviado continuam iguais. O worker aplica o
          novo valor na próxima mensagem, sem reiniciar.
          {ceiling !== null && ` O máximo é ${rateText(ceiling)}, o ritmo aprovado no início.`}
        </DialogDescription>
      </DialogHeader>
      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">Novo ritmo</legend>
        <div className="flex flex-wrap gap-2">
          {rateOptions(ceiling).map((option) => (
            <Button
              key={option}
              type="button"
              size="sm"
              variant={rate === option ? 'default' : 'outline'}
              aria-pressed={rate === option}
              disabled={option === current}
              onClick={() => {
                setRate(option)
                setError(null)
              }}
            >
              {rateText(option)}
              {option === current && ' (atual)'}
            </Button>
          ))}
        </div>
      </fieldset>
      <div className="space-y-1">
        <Label htmlFor="rate-reason">Motivo (opcional, fica na auditoria)</Label>
        <Input id="rate-reason" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Voltar
        </Button>
        <Button type="button" disabled={rate === null || change.isPending} onClick={submit}>
          {change.isPending && <LoaderCircle className="animate-spin" aria-hidden />}
          {rate === null ? 'Escolha um ritmo' : `Confirmar ${rateText(rate)}`}
        </Button>
      </DialogFooter>
    </DialogContent>
  )
}

const ISSUE_TEXT = {
  invalid: 'Informe data e hora válidas.',
  nonexistent: 'Esse horário não existe em São Paulo (mudança de horário).',
  ambiguous: 'Esse horário se repete em São Paulo (mudança de horário); escolha outro.',
} as const

function DeadlineDialog({ campaign, onClose }: { campaign: Campaign; onClose: () => void }) {
  const [local, setLocal] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string | null>(null)
  const change = useChangeCampaignDeadline()
  const started = campaign.status !== 'draft'

  const submit = () => {
    const parsed = saoPauloLocalToIso(local)
    if (parsed.issue) {
      setError(ISSUE_TEXT[parsed.issue])
      return
    }
    change.mutate(
      { campaignId: campaign.id, body: { send_deadline: parsed.iso, reason: reason.trim() || null } },
      {
        onSuccess: () => {
          toast.success('Prazo final definido.')
          onClose()
        },
        onError: (err) => setError(errorText(err, 'Não foi possível definir o prazo.')),
      },
    )
  }

  return (
    <DialogContent>
      <DialogHeader>
        <DialogTitle>{campaign.send_deadline ? 'Antecipar prazo final' : 'Definir prazo final'}</DialogTitle>
        <DialogDescription>
          Depois do prazo nenhuma mensagem sai: as que ainda estiverem na fila ou adiadas ficam como “prazo
          encerrado”, com o histórico preservado. O que já foi aceito não muda.
          {started && ' Em campanha iniciada, o prazo só pode ser definido ou antecipado, nunca adiado.'}
        </DialogDescription>
      </DialogHeader>
      <div className="space-y-1">
        <Label htmlFor="deadline-at">Prazo (horário de São Paulo)</Label>
        <Input
          id="deadline-at"
          type="datetime-local"
          min={nowInSaoPaulo()}
          value={local}
          onChange={(e) => {
            setLocal(e.target.value)
            setError(null)
          }}
        />
      </div>
      <div className="space-y-1">
        <Label htmlFor="deadline-reason">Motivo (opcional, fica na auditoria)</Label>
        <Input
          id="deadline-reason"
          maxLength={500}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Voltar
        </Button>
        <Button type="button" disabled={!local || change.isPending} onClick={submit}>
          {change.isPending && <LoaderCircle className="animate-spin" aria-hidden />}
          Confirmar prazo
        </Button>
      </DialogFooter>
    </DialogContent>
  )
}

/** Ajustes do admin numa campanha iniciada (ritmo) ou ainda não encerrada (prazo). Outros perfis não veem. */
export function SendControls({ campaign }: { campaign: Campaign }) {
  const isAdmin = useHasRole(ADMIN_ROLES)
  const [open, setOpen] = useState<'rate' | 'deadline' | null>(null)
  const canRate = RATE_EDITABLE.includes(campaign.status) && rateCeiling(campaign) !== null
  const canDeadline = DEADLINE_EDITABLE.includes(campaign.status)
  if (!isAdmin || (!canRate && !canDeadline)) return null
  const close = () => setOpen(null)

  return (
    <div className="flex flex-wrap gap-2">
      {canRate && (
        <Button type="button" variant="outline" size="sm" onClick={() => setOpen('rate')}>
          <Gauge aria-hidden />
          Ajustar ritmo
        </Button>
      )}
      {canDeadline && (
        <Button type="button" variant="outline" size="sm" onClick={() => setOpen('deadline')}>
          <CalendarClock aria-hidden />
          {campaign.send_deadline ? 'Antecipar prazo final' : 'Definir prazo final'}
        </Button>
      )}
      <Dialog open={open !== null} onOpenChange={(next) => !next && close()}>
        {open === 'rate' && <RateDialog campaign={campaign} onClose={close} />}
        {open === 'deadline' && <DeadlineDialog campaign={campaign} onClose={close} />}
      </Dialog>
    </div>
  )
}
