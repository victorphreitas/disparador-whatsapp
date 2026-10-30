import { CircleAlert } from 'lucide-react'
import { useId } from 'react'

import type { OutcomeType } from '@/api/campaigns'
import { Badge } from '@/components/ui/badge'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

import type { ButtonSlot } from '../suggestions'

const AUTOMATIC = '__automatic__'

const OUTCOME_LABELS: readonly { value: OutcomeType; label: string }[] = [
  { value: 'interest', label: 'Interesse' },
  { value: 'rejection', label: 'Rejeição' },
  { value: 'photos', label: 'Fotos' },
  { value: 'opt_out', label: 'Opt-out' },
  { value: 'other', label: 'Outro' },
]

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
      {slot.optOut && outcome && outcome !== 'opt_out' && (
        <p role="status" className="flex gap-1.5 text-sm text-amber-800">
          <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          Este botão continuará descadastrando o contato; a escolha só altera o funil.
        </p>
      )}
    </div>
  )
}

export function ButtonsSection({
  slots,
  outcomes,
  onChange,
}: {
  slots: readonly ButtonSlot[]
  outcomes: Record<string, OutcomeType>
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
          O desfecho define como a resposta entra no funil.
        </p>
      </div>
      {slots.map((slot) => (
        <ButtonRow
          key={slot.index}
          slot={slot}
          outcome={outcomes[String(slot.index)]}
          onChange={(outcome) => setOutcome(slot.index, outcome)}
        />
      ))}
    </section>
  )
}
