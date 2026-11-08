import { z } from 'zod'

import type { Campaign, CampaignCreateBody, CampaignPatchBody, OutcomeType } from '@/api/campaigns'

import type { CampaignDetails, ServerCampaign } from './wizardReducer'

// Limites de RatePerSecond e BudgetUsd no backend. Ritmo: o teto de coexistência do número (20 msg/s, D21);
// o backend recusa acima disso com 422. Valores menores continuam valendo.
const MAX_RATE = 20
const RATE_FORMAT = /^\d{1,2}([.,]\d{1,2})?$/
const BUDGET_FORMAT = /^\d{1,10}([.,]\d{1,2})?$/

/** Decimais vão como string, com ponto: Number() arredondaria o que o usuário digitou. */
export const toDecimal = (value: string) => value.trim().replace(',', '.')

function isRate(value: string): boolean {
  if (!value.trim()) return true
  const rate = Number(toDecimal(value))
  return RATE_FORMAT.test(value.trim()) && rate > 0 && rate <= MAX_RATE
}

export const campaignDetailsSchema = z
  .object({
    name: z
      .string()
      .refine((value) => value.trim().length > 0, 'Informe o nome da campanha.')
      .refine((value) => value.trim().length <= 200, 'Use no máximo 200 caracteres.'),
    description: z.string(),
    ratePerSecond: z.string().refine(isRate, 'Use um número maior que 0 e até 20.'),
    windowStart: z.string(),
    windowEnd: z.string(),
    budgetCapUsd: z
      .string()
      .refine(
        (value) => !value.trim() || BUDGET_FORMAT.test(value.trim()),
        'Use um valor em dólares, com até 2 casas decimais.',
      ),
  })
  .superRefine(({ windowStart, windowEnd }, context) => {
    if (Boolean(windowStart) !== Boolean(windowEnd)) {
      context.addIssue({
        code: 'custom',
        path: [windowStart ? 'windowEnd' : 'windowStart'],
        message: 'Informe início e fim juntos.',
      })
    } else if (windowStart && windowStart >= windowEnd) {
      context.addIssue({
        code: 'custom',
        path: ['windowEnd'],
        message: 'O fim precisa ser depois do início.',
      })
    }
  })

/** Campo vazio = null: a campanha usa o padrão do sistema. */
export function toCampaignBody(details: CampaignDetails) {
  return {
    name: details.name.trim(),
    description: details.description.trim() || null,
    rate_per_second: toDecimal(details.ratePerSecond) || null,
    send_window_start: details.windowStart || null,
    send_window_end: details.windowEnd || null,
    budget_cap_usd: toDecimal(details.budgetCapUsd) || null,
  } satisfies CampaignCreateBody
}

/** Só o que mudou: PATCH omite o que continua igual. */
export function campaignPatch(saved: CampaignDetails, details: CampaignDetails): CampaignPatchBody {
  const before = toCampaignBody(saved)
  const after = toCampaignBody(details)
  const keys = Object.keys(after) as (keyof typeof after)[]
  return Object.fromEntries(
    keys.filter((key) => before[key] !== after[key]).map((key) => [key, after[key]]),
  )
}

/** "5.00" → "5": o que a API devolve, escrito como o formulário escreveria. */
const fromDecimal = (value: string | null) =>
  value?.includes('.') ? value.replace(/\.?0+$/, '') : (value ?? '')

/** "09:00:00" → "09:00". */
const fromLocalTime = (value: string | null) => value?.replace(/^(\d{2}:\d{2}):00$/, '$1') ?? ''

function detailsFromCampaign(campaign: Campaign): CampaignDetails {
  return {
    name: campaign.name,
    description: campaign.description ?? '',
    ratePerSecond: fromDecimal(campaign.rate_per_second),
    windowStart: fromLocalTime(campaign.send_window_start),
    windowEnd: fromLocalTime(campaign.send_window_end),
    budgetCapUsd: fromDecimal(campaign.budget_cap_usd),
  }
}

export function toServerCampaign(campaign: Campaign): ServerCampaign {
  return {
    id: campaign.id,
    status: campaign.status,
    recipientsVersion: campaign.recipients_version,
    configVersion: campaign.config_version,
    details: detailsFromCampaign(campaign),
    outcomes: campaign.button_outcomes as Record<string, OutcomeType>,
  }
}

function sameDecimal(a: string | null, b: string | null): boolean {
  return a === b || (a !== null && b !== null && Number(a) === Number(b))
}

/** Campos da Tela 1 que entram na `config_version`: nome e descrição não afetam o disparo (D28). */
export function configDiffers(a: CampaignDetails, b: CampaignDetails): boolean {
  const [before, after] = [toCampaignBody(a), toCampaignBody(b)]
  return (
    before.send_window_start !== after.send_window_start ||
    before.send_window_end !== after.send_window_end ||
    !sameDecimal(before.rate_per_second, after.rate_per_second) ||
    !sameDecimal(before.budget_cap_usd, after.budget_cap_usd)
  )
}

/** Compara o valor, não a escrita: 1,50 e 1.5 são a mesma campanha. */
const DETAIL_LABELS: [string, (a: CampaignDetails, b: CampaignDetails) => boolean][] = [
  ['nome', (a, b) => a.name.trim() !== b.name.trim()],
  ['descrição', (a, b) => a.description.trim() !== b.description.trim()],
  [
    'ritmo',
    (a, b) => !sameDecimal(toCampaignBody(a).rate_per_second, toCampaignBody(b).rate_per_second),
  ],
  ['janela de envio', (a, b) => a.windowStart !== b.windowStart || a.windowEnd !== b.windowEnd],
  [
    'teto de orçamento',
    (a, b) => !sameDecimal(toCampaignBody(a).budget_cap_usd, toCampaignBody(b).budget_cap_usd),
  ],
]

/** Campos da Tela 1 em que os dois lados discordam, para mostrar ao usuário. */
export function differingDetails(a: CampaignDetails, b: CampaignDetails): string[] {
  return DETAIL_LABELS.filter(([, differs]) => differs(a, b)).map(([label]) => label)
}

type Outcomes = Record<string, OutcomeType>

/** As chaves são índices: o objeto as mantém em ordem numérica, seja qual for a ordem da gravação. */
export function outcomesDiffer(a: Outcomes, b: Outcomes): boolean {
  return JSON.stringify(a) !== JSON.stringify(b)
}

const CONFIG_FIELDS = [
  'rate_per_second',
  'send_window_start',
  'send_window_end',
  'budget_cap_usd',
] as const

/** O que a Tela 1 mudou na configuração. Tudo aqui exige `expected_config_version` no PATCH. */
export function configPatch(saved: CampaignDetails, details: CampaignDetails): CampaignPatchBody {
  const changes = campaignPatch(saved, details)
  return Object.fromEntries(CONFIG_FIELDS.filter((key) => key in changes).map((key) => [key, changes[key]]))
}

/**
 * O formulário depois de decidir pelo que o servidor tem: a configuração vem de lá, sem exceção; de nome e
 * descrição fica o que o usuário alterou. Depois do "Manter", o servidor já tem o que ele pediu.
 */
export function rebaseDetails(
  saved: CampaignDetails,
  local: CampaignDetails,
  server: CampaignDetails,
): CampaignDetails {
  const { ratePerSecond, windowStart, windowEnd, budgetCapUsd } = server
  const merged = mergeServerDetails(saved, local, server)
  return { ...merged, ratePerSecond, windowStart, windowEnd, budgetCapUsd }
}

/** Fica o que o usuário alterou; o resto acompanha o servidor, para o próximo PATCH não desfazer outra aba. */
export function mergeServerDetails(
  saved: CampaignDetails,
  local: CampaignDetails,
  server: CampaignDetails,
): CampaignDetails {
  const keys = Object.keys(server) as (keyof CampaignDetails)[]
  return Object.fromEntries(
    keys.map((key) => [key, local[key] === saved[key] ? server[key] : local[key]]),
  ) as unknown as CampaignDetails
}

/** "Campanha maio.csv" → "Campanha maio". */
export function nameFromFile(fileName: string): string {
  return fileName.replace(/\.[^.]+$/, '').trim().slice(0, 200)
}
