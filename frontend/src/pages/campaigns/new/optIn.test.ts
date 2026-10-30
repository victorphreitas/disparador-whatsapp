import { classifyOptIn, summarizeOptIn } from './optIn'

describe('classifyOptIn', () => {
  it.each(['sim', 's', 'yes', 'y', '1', 'true', 'x', 'opt-in', 'optin', 'opt in', ' SIM ', 'Yes', 'X'])(
    'autoriza %j',
    (value) => expect(classifyOptIn(value)).toBe('authorized'),
  )

  it.each(['nao', 'não', 'NÃO', ' Não ', 'n', 'no', '0', 'false', 'FALSE'])(
    'não autoriza %j',
    (value) => expect(classifyOptIn(value)).toBe('denied'),
  )

  it.each(['', '   ', null, undefined])('sem informação em %j', (value) =>
    expect(classifyOptIn(value)).toBe('empty'),
  )

  it.each(['talvez', 'simm', '2', 'opt_in', '-'])('não adivinha %j', (value) =>
    expect(classifyOptIn(value)).toBe('unknown'),
  )
})

describe('summarizeOptIn', () => {
  const headers = ['telefone', 'opt_in']
  const rows = (...values: string[]) => values.map((value) => ['21988887777', value])
  const group = (summary: ReturnType<typeof summarizeOptIn>, category: string) =>
    summary.groups.find((item) => item.category === category)

  it('conta por categoria e mostra até 3 exemplos distintos', () => {
    const summary = summarizeOptIn(
      headers,
      rows('sim', 'Sim', 'sim', 'x', '1', 'não', '', 'talvez'),
      'opt_in',
    )

    expect(summary.total).toBe(8)
    expect(group(summary, 'authorized')).toEqual({
      category: 'authorized',
      count: 5,
      examples: ['sim', 'Sim', 'x'],
    })
    expect(group(summary, 'denied')?.count).toBe(1)
    expect(group(summary, 'empty')).toEqual({ category: 'empty', count: 1, examples: [] })
    expect(group(summary, 'unknown')?.examples).toEqual(['talvez'])
  })

  it('sem coluna, tudo é "Sem informação no arquivo"', () => {
    const summary = summarizeOptIn(headers, rows('sim', 'não'), null)

    expect(group(summary, 'empty')?.count).toBe(2)
    expect(group(summary, 'authorized')?.count).toBe(0)
  })

  it('não mostra telefone nem com a coluna errada', () => {
    const summary = summarizeOptIn(headers, [['+55 (21) 98888-7777', ''], ['123456', '']], 'telefone')

    expect(group(summary, 'unknown')).toEqual({ category: 'unknown', count: 2, examples: [] })
  })

  it('corta exemplo longo', () => {
    const [example] = group(summarizeOptIn(headers, rows('a'.repeat(99)), 'opt_in'), 'unknown')?.examples ?? []

    expect(example).toHaveLength(30)
  })
})
