import { campaignDetailsSchema, campaignPatch, nameFromFile, toCampaignBody } from './campaignDetails'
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

  it.each(['0', '-1', '80.01', '81', 'abc', '1.234'])('recusa o ritmo %s', (ratePerSecond) => {
    expect(errorsOf({ ratePerSecond })).toEqual({
      ratePerSecond: 'Use um número maior que 0 e até 80.',
    })
  })

  it.each(['0.5', '2,5', '80', ' 10 '])('aceita o ritmo %s', (ratePerSecond) => {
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
