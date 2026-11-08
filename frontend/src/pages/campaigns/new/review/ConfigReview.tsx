import { CircleAlert, CircleCheck } from 'lucide-react'
import type { Dispatch, ReactNode } from 'react'

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { formatUSD } from '@/lib/format'

import { toDecimal } from '../campaignDetails'
import { OUTCOME_LABELS } from '../recipientMapping'
import {
  configReview,
  hasConfigConflict,
  type ServerCampaign,
  type WizardAction,
  type WizardState,
} from '../wizardReducer'

const SYSTEM_DEFAULT = 'Padrão do sistema'

function outcomeLabel(outcome: string): string {
  return OUTCOME_LABELS.find(({ value }) => value === outcome)?.label ?? outcome
}

/** Onde cada valor é editado: o "Alterar" da revisão leva até lá. */
export type ConfigField = 'rate' | 'window' | 'budget' | 'buttons'

function EditButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <Button
      variant="link"
      size="sm"
      className="h-auto p-0 text-xs"
      aria-label={`Alterar ${label}`}
      onClick={onClick}
    >
      Alterar
    </Button>
  )
}

function Value({
  label,
  field,
  onEdit,
  className,
  children,
}: {
  label: string
  field: ConfigField
  onEdit?: (field: ConfigField) => void
  className?: string
  children: ReactNode
}) {
  return (
    <div className={className}>
      <dt className="flex items-baseline gap-2 text-xs text-muted-foreground">
        {label}
        {onEdit && <EditButton label={label.toLowerCase()} onClick={() => onEdit(field)} />}
      </dt>
      <dd>{children}</dd>
    </div>
  )
}

export function ConfigValues({
  details,
  outcomes,
  onEdit,
  replyable = null,
}: {
  details: ServerCampaign['details']
  outcomes?: ServerCampaign['outcomes']
  /** Sem ele, os valores aparecem só para leitura (diálogos e conflito). */
  onEdit?: (field: ConfigField) => void
  /** Índices com resposta rápida, quando identificados: os demais desfechos não têm efeito. */
  replyable?: ReadonlySet<string> | null
}) {
  const { ratePerSecond, windowStart, windowEnd, budgetCapUsd } = details
  const buttons = Object.entries(outcomes ?? {}).sort(([a], [b]) => Number(a) - Number(b))
  return (
    <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-3">
      <Value label="Ritmo" field="rate" onEdit={onEdit}>
        {ratePerSecond ? `${ratePerSecond.replace('.', ',')} msg/s` : SYSTEM_DEFAULT}
      </Value>
      <Value label="Horário permitido" field="window" onEdit={onEdit}>
        {windowStart ? `${windowStart} às ${windowEnd}` : SYSTEM_DEFAULT}
      </Value>
      <Value label="Teto de orçamento" field="budget" onEdit={onEdit}>
        {budgetCapUsd ? formatUSD(Number(toDecimal(budgetCapUsd))) : 'Sem teto'}
      </Value>
      {buttons.length > 0 && (
        <Value label="Desfecho dos botões" field="buttons" onEdit={onEdit} className="sm:col-span-3">
          {buttons
            .map(
              ([index, outcome]) =>
                `Botão ${Number(index) + 1}: ${outcomeLabel(outcome)}${replyable && !replyable.has(index) ? ' (sem efeito)' : ''}`,
            )
            .join(' · ')}
        </Value>
      )}
    </dl>
  )
}

/** Mostra o que está no servidor. Só o clique registra a versão: abrir a tela não aprova nada. */
export function ConfigReview({
  campaign,
  state,
  dispatch,
  onEdit,
  replyable = null,
}: {
  campaign: ServerCampaign
  state: WizardState
  dispatch: Dispatch<WizardAction>
  onEdit?: (field: ConfigField) => void
  replyable?: ReadonlySet<string> | null
}) {
  const status = configReview(state)
  const conflict = hasConfigConflict(state)
  return (
    <section aria-label="Configuração de envio" className="space-y-3 rounded-lg border bg-card p-4">
      <div>
        <h2 className="font-medium">Configuração de envio</h2>
        <p className="text-sm text-muted-foreground">
          Confira os valores com que a campanha vai rodar. Ao iniciar, eles ficam travados: ritmo,
          horário permitido, teto de orçamento e desfecho dos botões não podem mais ser alterados,
          assim como a lista e a mensagem. Depois do início, só é possível pausar, retomar ou
          cancelar.
        </p>
      </div>
      {(status === 'changed' || conflict) && (
        <Alert>
          <CircleAlert aria-hidden />
          <AlertTitle>A configuração mudou depois da sua revisão</AlertTitle>
          <AlertDescription>
            Estes são os valores atuais. Confira e confirme de novo para continuar.
          </AlertDescription>
        </Alert>
      )}
      <ConfigValues details={campaign.details} outcomes={campaign.outcomes} onEdit={onEdit} replyable={replyable} />
      <p className="text-xs text-muted-foreground">
        O teto conta pela tabela de preços do sistema, não pela fatura: se o custo estimado for passar
        dele durante o envio, a campanha pausa.
      </p>
      {status === 'current' && !conflict ? (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <CircleCheck aria-hidden className="size-4" />
          <span>Configuração revisada.</span>
          <span>Se algum valor mudar, será preciso confirmar de novo.</span>
        </p>
      ) : (
        <Button
          variant="outline"
          disabled={status === 'checking'}
          onClick={() => dispatch({ type: 'CONFIG_REVIEWED', campaign })}
        >
          Confirmar estes valores
        </Button>
      )}
    </section>
  )
}
