const TIME_ZONE = 'America/Sao_Paulo'
const DAY_MS = 86_400_000
const LOCAL_FORMAT = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/

const offsetFormat = new Intl.DateTimeFormat('en-US', {
  timeZone: TIME_ZONE,
  timeZoneName: 'longOffset',
})

const localFormat = new Intl.DateTimeFormat('sv-SE', {
  timeZone: TIME_ZONE,
  dateStyle: 'short',
  timeStyle: 'short',
})

/** Offset em vigor no instante: "-03:00". */
function offsetAt(instant: Date): string {
  const name = offsetFormat.formatToParts(instant).find((part) => part.type === 'timeZoneName')
  return name?.value.replace('GMT', '') || '+00:00'
}

function offsetMs(offset: string): number {
  const sign = offset.startsWith('-') ? -1 : 1
  const [hours, minutes] = offset.slice(1).split(':').map(Number)
  return sign * (hours * 3_600_000 + minutes * 60_000)
}

export type LocalTimeIssue = 'invalid' | 'nonexistent' | 'ambiguous'

export type LocalTimeResult = { iso: string; issue?: never } | { iso?: never; issue: LocalTimeIssue }

/**
 * Valor de <input type="datetime-local"> lido como horário de São Paulo → ISO com o offset explícito:
 * "2026-11-01T09:00" → "2026-11-01T09:00:00-03:00".
 *
 * Nunca passa por `new Date(valorLocal)`, que usaria o fuso do navegador, e nunca gera sufixo Z: horário
 * local rotulado como UTC é o que fazia a API responder scheduled_in_past. Horário que o relógio pulou ou
 * repetiu numa mudança de horário de verão é recusado, nunca deslocado.
 */
export function saoPauloLocalToIso(local: string): LocalTimeResult {
  const match = LOCAL_FORMAT.exec(local)
  if (!match) return { issue: 'invalid' }
  const [year, month, day, hour, minute] = match.slice(1).map(Number)
  const wallClock = Date.UTC(year, month - 1, day, hour, minute)
  if (new Date(wallClock).toISOString().slice(0, 16) !== local) return { issue: 'invalid' }
  // Cada offset em vigor em volta da data é um candidato; só vale o que volta ao mesmo horário.
  const offsets = new Set([wallClock - DAY_MS, wallClock + DAY_MS].map((at) => offsetAt(new Date(at))))
  const valid = [...offsets].filter(
    (offset) => nowInSaoPaulo(new Date(wallClock - offsetMs(offset))) === local,
  )
  if (valid.length === 0) return { issue: 'nonexistent' }
  return valid.length === 1 ? { iso: `${local}:00${valid[0]}` } : { issue: 'ambiguous' }
}

/** Agora em São Paulo no formato de <input type="datetime-local">: "2026-10-30T15:14". */
export function nowInSaoPaulo(now: Date = new Date()): string {
  return localFormat.format(now).replace(' ', 'T')
}
