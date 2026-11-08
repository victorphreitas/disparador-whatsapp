import { CircleAlert } from 'lucide-react'
import { useId } from 'react'

import type { OutcomeType } from '@/api/campaigns'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

import { OUTCOME_LABELS } from '../recipientMapping'
import { type ButtonSlot, externalAction } from '../suggestions'

const AUTOMATIC = '__automatic__'

/** Link e ligação: o clique sai do WhatsApp e não volta como resposta, então não há desfecho a escolher. */
function ExternalButtonRow({ slot }: { slot: ButtonSlot }) {
  const label = `Botão ${slot.index + 1}: ${slot.texts.join(' / ')}`
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-sm font-medium">{label}</p>
        {slot.external.map((type) => (
          <Badge key={type} variant="outline">
            {externalAction(type).badge}
          </Badge>
        ))}
      </div>
      <p className="text-sm text-muted-foreground">
        Ação externa: {slot.external.map((type) => externalAction(type).action).join(' ou ')}. O clique não
        volta como resposta, por isso não há desfecho para classificar.
      </p>
    </div>
  )
}

function ButtonRow({
  slot,
  outcome,
  onChange,
}: {
  slot: ButtonSlot
  outcome: OutcomeType | undefined
  onChange: (outcome: OutcomeType | null) => void
}) {
  const id = useId()
  const divergent = slot.outcome === null
  const label = `Botão ${slot.index + 1}: ${slot.texts.join(' / ')}`
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Label htmlFor={id}>{label}</Label>
        {slot.optOut && <Badge variant="destructive">Descadastro</Badge>}
      </div>
      <Select
        value={outcome ?? AUTOMATIC}
        onValueChange={(next) => onChange(next === AUTOMATIC ? null : (next as OutcomeType))}
      >
        <SelectTrigger id={id} className="w-full">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {divergent && <SelectItem value={AUTOMATIC}>Automático pelo texto</SelectItem>}
          {OUTCOME_LABELS.map((option) => (
            <SelectItem key={option.value} value={option.value}>
              {option.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {slot.external.length > 0 && (
        <p className="text-xs text-muted-foreground">
          Em parte dos templates este botão é uma ação externa ({slot.external.map((type) => externalAction(type).badge).join(', ')}):
          lá o clique não volta como resposta e o desfecho não se aplica.
        </p>
      )}
      {slot.optOut && outcome && outcome !== 'opt_out' && (
        <p role="status" className="flex gap-1.5 text-sm text-amber-800">
          <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          Este botão continuará descadastrando o contato; a escolha só altera o funil.
        </p>
      )}
    </div>
  )
}

export interface AdjustedOutcome {
  index: number
  /** Tipos de ação externa no índice; vazio quando o template não tem botão nele. */
  external: readonly string[]
}

/** Desfechos gravados sem efeito: saem no próximo PATCH, e a pessoa sabe antes. */
function AdjustedNotice({ adjusted }: { adjusted: readonly AdjustedOutcome[] }) {
  const describe = ({ index, external }: AdjustedOutcome) =>
    `Botão ${index + 1} (${external.length > 0 ? external.map((type) => externalAction(type).badge).join(', ') : 'não existe no template'})`
  return (
    <Alert role="note">
      <CircleAlert aria-hidden />
      <AlertTitle>Desfechos salvos que serão ajustados</AlertTitle>
      <AlertDescription>
        <p>
          A campanha tem desfecho salvo para {adjusted.length === 1 ? 'um botão que não gera' : 'botões que não geram'}{' '}
          resposta: {adjusted.map(describe).join(', ')}. Esse desfecho não tinha efeito e será removido quando você
          validar os destinatários.
        </p>
        <p>Os desfechos das respostas rápidas continuam como estão. Depois, confirme a configuração de novo na revisão.</p>
      </AlertDescription>
    </Alert>
  )
}

export function ButtonsSection({
  slots,
  outcomes,
  adjusted = [],
  onChange,
}: {
  slots: readonly ButtonSlot[]
  outcomes: Record<string, OutcomeType>
  adjusted?: readonly AdjustedOutcome[]
  onChange: (outcomes: Record<string, OutcomeType>) => void
}) {
  const setOutcome = (index: number, outcome: OutcomeType | null) => {
    const { [String(index)]: _removed, ...rest } = outcomes
    onChange(outcome ? { ...rest, [String(index)]: outcome } : rest)
  }

  return (
    <section aria-label="Botões" className="space-y-4 rounded-lg border bg-card p-4">
      <div>
        <h2 className="font-medium">Botões</h2>
        <p className="text-sm text-muted-foreground">
          O desfecho define como a resposta a um botão de resposta rápida entra no funil. O texto e o
          comportamento do botão no WhatsApp não mudam.
        </p>
      </div>
      {adjusted.length > 0 && <AdjustedNotice adjusted={adjusted} />}
      {slots.map((slot) =>
        slot.replyable ? (
          <ButtonRow
            key={slot.index}
            slot={slot}
            outcome={outcomes[String(slot.index)]}
            onChange={(outcome) => setOutcome(slot.index, outcome)}
          />
        ) : (
          <ExternalButtonRow key={slot.index} slot={slot} />
        ),
      )}
    </section>
  )
}
