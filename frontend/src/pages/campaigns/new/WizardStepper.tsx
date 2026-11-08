import { cn } from 'cn'
import { Check } from 'lucide-react'

import type { WizardStep } from './wizardReducer'

const STEPS: readonly { step: WizardStep; title: string; detail: string }[] = [
  { step: 1, title: 'Campanha e arquivo', detail: 'Dados, horário e arquivo' },
  { step: 2, title: 'Mapeamento e validação', detail: 'Mensagem, contatos e validação' },
  { step: 3, title: 'Revisão e disparo', detail: 'Custo, início e confirmação' },
]

interface WizardStepperProps {
  current: WizardStep
  canEnter: (step: WizardStep) => boolean
  onSelect: (step: WizardStep) => void
}

export function WizardStepper({ current, canEnter, onSelect }: WizardStepperProps) {
  return (
    <nav aria-label="Etapas da campanha">
      <ol className="grid gap-2 sm:grid-cols-3">
        {STEPS.map(({ step, title, detail }) => {
          const active = step === current
          const done = step < current
          return (
            <li key={step}>
              <button
                type="button"
                aria-current={active ? 'step' : undefined}
                disabled={!active && !done && !canEnter(step)}
                onClick={() => onSelect(step)}
                className={cn(
                  'flex w-full items-center gap-3 rounded-lg border bg-card p-3 text-left transition-colors',
                  'enabled:hover:bg-accent/50 disabled:cursor-not-allowed disabled:opacity-60',
                  active && 'border-primary',
                )}
              >
                <span
                  aria-hidden
                  className={cn(
                    'grid size-7 shrink-0 place-items-center rounded-full bg-muted font-mono text-xs',
                    (active || done) && 'bg-primary text-primary-foreground',
                  )}
                >
                  {done ? <Check className="size-3.5" /> : step}
                </span>
                <span className="min-w-0">
                  <span className="block truncate text-sm font-medium">{title}</span>
                  <span className="block truncate text-xs text-muted-foreground">{detail}</span>
                </span>
              </button>
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
