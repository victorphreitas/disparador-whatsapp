import { z } from 'zod'

import type { CampaignCreateBody, CampaignPatchBody } from '@/api/campaigns'

import type { CampaignDetails } from './wizardReducer'

// Limites de RatePerSecond e BudgetUsd no backend.
const MAX_RATE = 80
const RATE_FORMAT = /^\d{1,2}([.,]\d{1,2})?$/
const BUDGET_FORMAT = /^\d{1,10}([.,]\d{1,2})?$/

/** Decimais vão como string, com ponto: Number() arredondaria o que o usuário digitou. */
const toDecimal = (value: string) => value.trim().replace(',', '.')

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
    ratePerSecond: z.string().refine(isRate, 'Use um número maior que 0 e até 80.'),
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

/** "Campanha maio.csv" → "Campanha maio". */
export function nameFromFile(fileName: string): string {
  return fileName.replace(/\.[^.]+$/, '').trim().slice(0, 200)
}
