import { type Dispatch, useEffect, useId, useRef } from 'react'

import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { formatDateTime } from '@/lib/format'
import { nowInSaoPaulo } from '@/lib/timezone'

import type { WizardAction, WizardState } from '../wizardReducer'
import { currentSchedule, isOutsideWindow } from './startChecks'

export const NOT_INSTANT =
  'Iniciar não envia tudo de uma vez: as mensagens saem aos poucos, no ritmo configurado, respeitando o horário permitido e o limite de 24 horas.'

/** Os quatro conceitos de tempo que costumam se confundir, com a semântica do backend. */
function TimeConcepts({ state }: { state: WizardState }) {
  const { windowStart = '', windowEnd = '' } = state.server?.details ?? {}
  const window = windowStart ? `entre ${windowStart} e ${windowEnd}` : 'no horário padrão do sistema'
  return (
    <div className="rounded-md border bg-muted/40 p-3">
      <h3 className="text-sm font-medium">Como o tempo funciona nesta campanha</h3>
      <dl className="mt-2 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
        <div>
          <dt className="font-medium">Início</dt>
          <dd className="text-muted-foreground">
            Quando a campanha começa: agora ou na data agendada abaixo. Acontece uma vez.
          </dd>
        </div>
        <div>
          <dt className="font-medium">Horário permitido</dt>
          <dd className="text-muted-foreground">
            As mensagens pendentes só saem {window}, horário de São Paulo, nos dias de envio do
            sistema. Fora dele, aguardam.
          </dd>
        </div>
        <div>
          <dt className="font-medium">Novas tentativas</dt>
          <dd className="text-muted-foreground">
            Se o WhatsApp recusar uma mensagem temporariamente, o sistema tenta de novo só para aquele
            contato, mais tarde (em alguns casos, depois de 24 horas). A campanha continua em andamento
            enquanto houver tentativas pendentes.
          </dd>
        </div>
        <div>
          <dt className="font-medium">Recorrência</dt>
          <dd className="text-muted-foreground">
            Não existe: a campanha não se repete em outros dias. Para enviar de novo, crie outra
            campanha.
          </dd>
        </div>
      </dl>
    </div>
  )
}

function WindowNotice({ state }: { state: WizardState }) {
  const { schedule, server } = state
  const { windowStart = '', windowEnd = '' } = server?.details ?? {}
  const moment = schedule.mode === 'scheduled' ? schedule.localDateTime : nowInSaoPaulo()
  if (!moment) return null
  if (isOutsideWindow(moment, windowStart, windowEnd)) {
    return (
      <p role="status" className="text-sm text-amber-800">
        {schedule.mode === 'scheduled' ? 'Esse horário está' : 'Agora está'} fora da janela de envio (
        {windowStart} às {windowEnd}). A campanha inicia, mas as mensagens aguardam o horário permitido.
      </p>
    )
  }
  return (
    <p className="text-sm text-muted-foreground">
      Fora do horário permitido ou dos dias de envio, as mensagens aguardam a abertura seguinte.
    </p>
  )
}

export function ScheduleField({
  state,
  dispatch,
}: {
  state: WizardState
  dispatch: Dispatch<WizardAction>
}) {
  const id = useId()
  const { schedule, scheduleError } = state
  const scheduled = schedule.mode === 'scheduled'
  const check = currentSchedule(state)
  const typedError = scheduled && schedule.localDateTime ? check.message : undefined
  const error = scheduleError ?? typedError ?? null

  // O botão de revisar fica bloqueado: sem isto, o foco de quem usa teclado se perderia ao fechar o diálogo.
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (scheduleError) input.current?.focus()
  }, [scheduleError])

  const setMode = (mode: 'now' | 'scheduled') =>
    dispatch({
      type: 'SET_SCHEDULE',
      schedule: mode === 'now' ? { mode } : { mode, localDateTime: '' },
    })

  return (
    <section aria-label="Início da campanha" className="space-y-3 rounded-lg border bg-card p-4">
      <h2 className="font-medium">Início da campanha</h2>
      <fieldset className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
        <legend className="sr-only">Quando iniciar</legend>
        <label className="flex items-center gap-2">
          <input
            type="radio"
            name={id}
            className="size-4 accent-primary"
            checked={!scheduled}
            onChange={() => setMode('now')}
          />
          Iniciar agora
        </label>
        <label className="flex items-center gap-2">
          <input
            type="radio"
            name={id}
            className="size-4 accent-primary"
            checked={scheduled}
            onChange={() => setMode('scheduled')}
          />
          Agendar início
        </label>
      </fieldset>
      {scheduled && (
        <div className="space-y-1 sm:max-w-xs">
          <Label htmlFor={`${id}-at`}>Data e hora em São Paulo</Label>
          <Input
            ref={input}
            id={`${id}-at`}
            type="datetime-local"
            min={nowInSaoPaulo()}
            value={schedule.localDateTime}
            aria-invalid={error !== null}
            aria-describedby={error ? `${id}-error` : undefined}
            onChange={(event) =>
              dispatch({
                type: 'SET_SCHEDULE',
                schedule: { mode: 'scheduled', localDateTime: event.target.value },
              })
            }
          />
        </div>
      )}
      {error && (
        <p id={`${id}-error`} role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      {check.scheduledAt && (
        <p className="text-sm">
          Início em {formatDateTime(check.scheduledAt)}, horário de São Paulo, seja qual for o fuso
          deste computador. A partir daí, as mensagens saem aos poucos, só no horário permitido, até a
          lista acabar.
        </p>
      )}
      <WindowNotice state={state} />
      <p className="text-sm text-muted-foreground">{NOT_INSTANT}</p>
      <TimeConcepts state={state} />
    </section>
  )
}
