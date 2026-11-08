import { ChevronLeft, ChevronRight, CircleAlert, CircleCheck, CircleHelp, CircleSlash } from 'lucide-react'
import { useId, useState } from 'react'

import type { OutcomeType } from '@/api/campaigns'
import { useTemplatePreview } from '@/api/templates'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { WhatsAppBubble } from '@/components/WhatsAppBubble'
import { useDebouncedValue } from '@/hooks/useDebouncedValue'
import { maskPhone } from '@/lib/format'

import { isWarningCode, reasonLabel } from '../reasons'
import { OUTCOME_LABELS } from '../recipientMapping'
import { externalAction, isOptOutButton, isQuickReply } from '../suggestions'
import type { LivePreviewInput, RowPreview } from '../templateMapping'
import { maskPhonesIn } from '../validation/report'
import type { RowEligibility } from './rowEligibility'

const formatCount = (value: number) => value.toLocaleString('pt-BR')
const outcomeLabel = (outcome: OutcomeType) =>
  OUTCOME_LABELS.find(({ value }) => value === outcome)?.label ?? outcome

function PreviewBubble({ input }: { input: LivePreviewInput }) {
  const body = useDebouncedValue(input.body)
  const preview = useTemplatePreview(input.template.id, body)
  const errors = preview.data?.errors ?? []
  // Só sobra resposta anterior enquanto a mesma linha e o mesmo template recalculam (ex.: troca de variável):
  // trocar de linha ou de template remonta este componente, sem herdar nada.
  const updating = preview.isPlaceholderData || JSON.stringify(body) !== JSON.stringify(input.body)

  if (preview.isError) {
    return (
      <Alert variant="destructive">
        <CircleAlert aria-hidden />
        <AlertDescription>
          <p>Não foi possível montar a prévia: {preview.error.message}</p>
          <Button variant="outline" size="sm" className="mt-2" onClick={() => void preview.refetch()}>
            Tentar de novo
          </Button>
        </AlertDescription>
      </Alert>
    )
  }

  return (
    <div className="space-y-2" aria-busy={updating || !preview.data}>
      <div className="wa-wallpaper flex justify-end rounded-lg px-4 py-6">
        {preview.data ? (
          <WhatsAppBubble
            {...preview.data.preview}
            className={updating ? 'opacity-60 transition-opacity' : 'transition-opacity'}
          />
        ) : (
          <Skeleton className="h-32 w-full" />
        )}
      </div>
      {!preview.data && <p className="sr-only">Montando a prévia desta linha...</p>}
      {errors.length > 0 && (
        <ul aria-label="Pendências desta linha" className="space-y-1 text-xs text-muted-foreground">
          {errors.map((error) => (
            <li key={error}>{error}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** Anterior, próximo e ir direto para um número: arquivos podem ter milhares de linhas. */
function RecipientNav({
  index,
  total,
  onChange,
}: {
  index: number
  total: number
  onChange: (index: number) => void
}) {
  const id = useId()
  // Texto só enquanto a pessoa digita; fora disso, o campo mostra a linha aberta.
  const [editing, setEditing] = useState<string | null>(null)

  const apply = (text: string) => {
    setEditing(text)
    const value = Number(text)
    if (Number.isInteger(value) && value >= 1 && value <= total) onChange(value - 1)
  }

  return (
    <div className="flex items-center gap-2">
      <Button
        variant="outline"
        size="icon"
        aria-label="Destinatário anterior"
        disabled={index === 0}
        onClick={() => onChange(index - 1)}
      >
        <ChevronLeft aria-hidden />
      </Button>
      <label htmlFor={id} className="flex items-center gap-1.5 text-sm">
        <span>Destinatário</span>
        <input
          id={id}
          type="number"
          inputMode="numeric"
          min={1}
          max={total}
          value={editing ?? String(index + 1)}
          onChange={(event) => apply(event.target.value)}
          onBlur={() => setEditing(null)}
          className="h-8 w-16 rounded-md border bg-background px-2 text-right tabular-nums outline-none focus-visible:ring-2 focus-visible:ring-ring"
        />
        <span>de {formatCount(total)}</span>
      </label>
      <Button
        variant="outline"
        size="icon"
        aria-label="Próximo destinatário"
        disabled={index >= total - 1}
        onClick={() => onChange(index + 1)}
      >
        <ChevronRight aria-hidden />
      </Button>
    </div>
  )
}

function EligibilityNote({ eligibility }: { eligibility: RowEligibility }) {
  switch (eligibility.kind) {
    case 'unvalidated':
      return (
        <p className="flex gap-1.5 text-xs text-muted-foreground">
          <CircleHelp className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          Ainda sem validação para o arquivo e o mapeamento atuais: é ela que diz se esta linha será enviada.
        </p>
      )
    case 'eligible':
      return (
        <p className="flex gap-1.5 text-xs font-medium text-emerald-900">
          <CircleCheck className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          Elegível para envio na última validação.
        </p>
      )
    case 'unknown':
      return (
        <p className="flex gap-1.5 text-xs text-muted-foreground">
          <CircleHelp className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          O relatório não traz o resultado desta linha. Baixe as linhas excluídas no relatório para conferir.
        </p>
      )
    case 'excluded':
      return (
        <div className="space-y-1 rounded-md border border-destructive/40 p-2 text-xs">
          <p className="flex gap-1.5 font-medium text-destructive">
            <CircleSlash className="mt-0.5 size-3.5 shrink-0" aria-hidden />
            Excluída: esta linha não será enviada.
          </p>
          <ul className="space-y-0.5">
            {eligibility.errors.map(({ code, message }) => (
              <li key={`${code}-${message}`}>
                <span className="font-medium">{reasonLabel(code)}</span>
                {isWarningCode(code) && (
                  <Badge variant="outline" className="ml-1">
                    Aviso
                  </Badge>
                )}
                {message && <span className="block text-muted-foreground">{maskPhonesIn(message)}</span>}
              </li>
            ))}
          </ul>
        </div>
      )
  }
}

/** Liga o texto aprovado de cada botão ao desfecho da campanha. Não muda nada no WhatsApp. */
function ButtonOutcomes({
  buttons,
  outcomes,
}: {
  buttons: readonly { index: number; text: string; type?: string }[]
  outcomes: Record<string, OutcomeType>
}) {
  const hasReplies = buttons.some(({ type }) => isQuickReply(type))
  return (
    <section aria-label="Desfechos dos botões" className="space-y-2 border-t pt-3">
      <h3 className="text-sm font-medium">
        {hasReplies ? 'Como cada resposta será classificada' : 'Botões deste template'}
      </h3>
      <ul className="space-y-1.5 text-sm">
        {buttons.map(({ index, text, type }) => {
          if (!isQuickReply(type)) {
            const external = externalAction((type ?? '').toUpperCase())
            return (
              <li key={index} className="space-y-0.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span>“{text}”</span>
                  <Badge variant="outline">{external.badge}</Badge>
                </div>
                <p className="text-xs text-muted-foreground">
                  Ação externa: {external.action}. Sem resposta para classificar.
                </p>
              </li>
            )
          }
          const outcome = outcomes[String(index)]
          return (
            <li key={index} className="space-y-0.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span>“{text}”</span>
                <Badge variant={outcome === 'opt_out' ? 'destructive' : 'secondary'}>
                  {outcome ? outcomeLabel(outcome) : 'Automático pelo texto'}
                </Badge>
              </div>
              {isOptOutButton(text) && outcome !== 'opt_out' && (
                <p className="text-xs text-amber-800">
                  Este botão sempre descadastra o contato; o desfecho só muda como ele conta no funil.
                </p>
              )}
            </li>
          )
        })}
      </ul>
      {hasReplies && (
        <p className="text-xs text-muted-foreground">
          O desfecho define como a futura resposta a cada botão de resposta rápida será classificada nesta
          campanha.
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        O texto, o link, o telefone e o comportamento dos botões no WhatsApp continuam os do template aprovado.
      </p>
      {hasReplies && (
        <p className="text-xs text-muted-foreground">
          A classificação automática das respostas ainda está em implementação e não foi comprovada em produção.
        </p>
      )}
    </section>
  )
}

const UNAVAILABLE: Record<Exclude<RowPreview['kind'], 'ready'>, string> = {
  choose_template: 'Escolha o template para ver como a mensagem vai ficar.',
  choose_column: 'Escolha a coluna do template para ver como a mensagem vai ficar.',
  missing_template: '',
  no_template: 'Esta linha não indica template e não há template padrão: ela não pode ser enviada assim.',
  no_row: 'O arquivo não tem esta linha.',
}

export interface RecipientIdentity {
  name: string | null
  phone: string | null
}

export function LivePreview({
  preview,
  index,
  total,
  onIndexChange,
  identity,
  eligibility,
  outcomes,
}: {
  preview: RowPreview
  index: number
  total: number
  onIndexChange: (index: number) => void
  identity: RecipientIdentity
  eligibility: RowEligibility
  outcomes: Record<string, OutcomeType>
}) {
  const template = preview.kind === 'ready' ? preview.input.template : null
  return (
    <section aria-label="Prévia da mensagem" className="space-y-3 rounded-lg border bg-card p-4">
      <div className="space-y-2">
        <h2 className="font-medium">Prévia por destinatário</h2>
        <RecipientNav index={index} total={total} onChange={onIndexChange} />
        <p aria-live="polite" className="text-sm">
          <span className="font-medium">{identity.name || 'Sem nome'}</span>
          {' · '}
          <span className="font-mono text-xs">{identity.phone ? maskPhone(identity.phone) : 'sem telefone'}</span>
          {template && (
            <span className="block text-xs text-muted-foreground">
              {template.name} ({template.language})
            </span>
          )}
        </p>
        <EligibilityNote eligibility={eligibility} />
      </div>

      {preview.kind === 'ready' ? (
        <>
          {eligibility.kind === 'excluded' && (
            <p className="text-xs text-muted-foreground">Mensagem que seria montada para esta linha:</p>
          )}
          <PreviewBubble key={`${preview.input.template.id}:${index}`} input={preview.input} />
          {preview.input.template.buttons.length > 0 && (
            <ButtonOutcomes buttons={preview.input.template.buttons} outcomes={outcomes} />
          )}
        </>
      ) : (
        <p className="text-sm text-muted-foreground">
          {preview.kind === 'missing_template'
            ? `O template “${preview.label}” indicado nesta linha não está entre os aprovados para esta campanha: ela não pode ser enviada assim.`
            : UNAVAILABLE[preview.kind]}
        </p>
      )}
    </section>
  )
}
