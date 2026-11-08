const LOCALE = 'pt-BR'
const TIME_ZONE = 'America/Sao_Paulo'
const EMPTY = '—'

const dateTimeFormat = new Intl.DateTimeFormat(LOCALE, {
  timeZone: TIME_ZONE,
  dateStyle: 'short',
  timeStyle: 'short',
})

const timeFormat = new Intl.DateTimeFormat(LOCALE, { timeZone: TIME_ZONE, timeStyle: 'short' })

// Preço de mensagem é fração de centavo: duas casas arredondariam US$ 0,0068 para US$ 0,01.
const usdFormat = new Intl.NumberFormat(LOCALE, {
  style: 'currency',
  currency: 'USD',
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
})

const brlFormat = new Intl.NumberFormat(LOCALE, { style: 'currency', currency: 'BRL' })

const percentFormat = new Intl.NumberFormat(LOCALE, {
  style: 'percent',
  minimumFractionDigits: 0,
  maximumFractionDigits: 1,
})

type Maybe<T> = T | null | undefined

function isMissing(value: Maybe<number>): value is null | undefined {
  return value === null || value === undefined || Number.isNaN(value)
}

/** 2026-10-30T14:31:00Z → 30/10/2026, 11:31 (sempre no horário de São Paulo). */
export function formatDateTime(value: Maybe<string | Date>): string {
  if (!value) return EMPTY
  const date = value instanceof Date ? value : new Date(value)
  return Number.isNaN(date.getTime()) ? EMPTY : dateTimeFormat.format(date)
}

/** 14:31 no horário de São Paulo. */
export function formatTime(value: string | Date): string {
  return timeFormat.format(value instanceof Date ? value : new Date(value))
}

export function formatUSD(value: Maybe<number>): string {
  return isMissing(value) ? EMPTY : usdFormat.format(value)
}

export function formatBRL(value: Maybe<number>): string {
  return isMissing(value) ? EMPTY : brlFormat.format(value)
}

/** Recebe uma fração: 0.123 → 12,3%. */
export function formatPercent(value: Maybe<number>): string {
  return isMissing(value) ? EMPTY : percentFormat.format(value)
}

function digitsOf(phone: string): string {
  return phone.replace(/\D/g, '')
}

/** 5521987654101 → 5521*****4101 */
export function maskPhone(phone: Maybe<string>): string {
  if (!phone) return EMPTY
  const digits = digitsOf(phone)
  if (digits.length <= 8) return '*'.repeat(Math.max(digits.length - 4, 0)) + digits.slice(-4)
  return digits.slice(0, 4) + '*'.repeat(digits.length - 8) + digits.slice(-4)
}

/** 5521987654101 → (21) 98765-4101. Número que não é BR volta só com os dígitos. */
export function formatPhone(phone: Maybe<string>): string {
  if (!phone) return EMPTY
  const digits = digitsOf(phone)
  if (!/^55\d{10,11}$/.test(digits)) return digits
  const national = digits.slice(2)
  return `(${national.slice(0, 2)}) ${national.slice(2, -4)}-${national.slice(-4)}`
}
