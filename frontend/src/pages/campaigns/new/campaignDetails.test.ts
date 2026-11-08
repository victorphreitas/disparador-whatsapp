import type { Campaign } from '@/api/campaigns'

import {
  campaignDetailsSchema,
  campaignPatch,
  configDiffers,
  mergeServerDetails,
  nameFromFile,
  toCampaignBody,
  toServerCampaign,
} from './campaignDetails'
import { initialWizardState } from './wizardReducer'

const DETAILS = { ...initialWizardState().details, name: 'Bodytech' }

const errorsOf = (details: Partial<typeof DETAILS>) => {
  const result = campaignDetailsSchema.safeParse({ ...DETAILS, ...details })
  return result.success ? {} : Object.fromEntries(result.error.issues.map((i) => [i.path[0], i.message]))
}

describe('campaignDetailsSchema', () => {
  it('aceita só o nome: o resto usa o padrão do sistema', () => {
    expect(errorsOf({})).toEqual({})
  })

  it('exige nome de verdade, com até 200 caracteres', () => {
    expect(errorsOf({ name: '   ' })).toEqual({ name: 'Informe o nome da campanha.' })
    expect(errorsOf({ name: 'a'.repeat(201) })).toEqual({ name: 'Use no máximo 200 caracteres.' })
  })

  it.each(['0', '-1', '20.01', '21', '80', 'abc', '1.234'])('recusa o ritmo %s', (ratePerSecond) => {
    expect(errorsOf({ ratePerSecond })).toEqual({
      ratePerSecond: 'Use um número maior que 0 e até 20.',
    })
  })

  it.each(['0.5', '2,5', '19,99', '20', ' 10 '])('aceita o ritmo %s', (ratePerSecond) => {
    expect(errorsOf({ ratePerSecond })).toEqual({})
  })

  it.each(['12345678901', '1.999', 'muito'])('recusa o orçamento %s', (budgetCapUsd) => {
    expect(errorsOf({ budgetCapUsd })).toHaveProperty('budgetCapUsd')
  })

  it('janela precisa de início e fim, nessa ordem', () => {
    expect(errorsOf({ windowStart: '09:00' })).toEqual({ windowEnd: 'Informe início e fim juntos.' })
    expect(errorsOf({ windowEnd: '18:00' })).toEqual({ windowStart: 'Informe início e fim juntos.' })
    expect(errorsOf({ windowStart: '18:00', windowEnd: '09:00' })).toEqual({
      windowEnd: 'O fim precisa ser depois do início.',
    })
    expect(errorsOf({ windowStart: '09:00', windowEnd: '09:00' })).toHaveProperty('windowEnd')
    expect(errorsOf({ windowStart: '09:00', windowEnd: '18:00' })).toEqual({})
  })
})

describe('corpo da API', () => {
  it('campo vazio vira null e decimal vai como texto com ponto', () => {
    expect(toCampaignBody({ ...DETAILS, name: ' Bodytech ', ratePerSecond: '2,5' })).toEqual({
      name: 'Bodytech',
      description: null,
      rate_per_second: '2.5',
      send_window_start: null,
      send_window_end: null,
      budget_cap_usd: null,
    })
  })

  it('PATCH leva só o que mudou, e null limpa o campo', () => {
    const saved = { ...DETAILS, ratePerSecond: '5', description: 'Antiga' }
    expect(campaignPatch(saved, saved)).toEqual({})
    expect(campaignPatch(saved, { ...saved, name: 'Novo', ratePerSecond: '' })).toEqual({
      name: 'Novo',
      rate_per_second: null,
    })
  })

  it('tira a extensão do nome do arquivo', () => {
    expect(nameFromFile('Campanha maio.v2.csv')).toBe('Campanha maio.v2')
  })
})

describe('valores do servidor', () => {
  const campaign = {
    id: 7,
    status: 'draft',
    name: 'Bodytech',
    description: null,
    recipients_version: 3,
    config_version: 2,
    rate_per_second: '10.00',
    send_window_start: '09:00:00',
    send_window_end: '18:30:15',
    budget_cap_usd: '2.50',
    button_outcomes: { '0': 'interest' },
  } as unknown as Campaign

  it('escreve os valores como o formulário escreveria', () => {
    expect(toServerCampaign(campaign)).toEqual({
      id: 7,
      status: 'draft',
      recipientsVersion: 3,
      configVersion: 2,
      outcomes: { '0': 'interest' },
      details: {
        name: 'Bodytech',
        description: '',
        ratePerSecond: '10',
        windowStart: '09:00',
        windowEnd: '18:30:15',
        budgetCapUsd: '2.5',
      },
    })
  })

  it('valores iguais em outra escrita não são diferença', () => {
    const { details } = toServerCampaign(campaign)

    expect(configDiffers(details, { ...details, ratePerSecond: '10,00' })).toBe(false)
    expect(configDiffers(details, { ...details, budgetCapUsd: ' 2.50 ' })).toBe(false)
  })

  it.each([
    ['ritmo', { ratePerSecond: '11' }],
    ['início', { windowStart: '08:00' }],
    ['fim', { windowEnd: '19:00' }],
    ['teto', { budgetCapUsd: '' }],
  ])('%s é diferença de configuração', (_, change) => {
    const { details } = toServerCampaign(campaign)

    expect(configDiffers(details, { ...details, ...change })).toBe(true)
  })

  it('nome e descrição não são configuração', () => {
    expect(configDiffers(DETAILS, { ...DETAILS, name: 'Outro', description: 'Nova' })).toBe(false)
  })

  it('fica o que foi digitado; o resto acompanha o servidor', () => {
    const saved = { ...DETAILS, ratePerSecond: '1', budgetCapUsd: '10' }
    const local = { ...saved, budgetCapUsd: '30' }
    const server = { ...saved, ratePerSecond: '9', budgetCapUsd: '20' }

    expect(mergeServerDetails(saved, local, server)).toEqual({
      ...saved,
      ratePerSecond: '9',
      budgetCapUsd: '30',
    })
  })
})
