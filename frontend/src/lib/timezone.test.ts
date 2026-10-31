import { nowInSaoPaulo, saoPauloLocalToIso } from './timezone'

describe('saoPauloLocalToIso', () => {
  const originalTz = process.env.TZ

  afterEach(() => {
    process.env.TZ = originalTz
  })

  it('mantém o horário digitado e acrescenta o offset de São Paulo', () => {
    expect(saoPauloLocalToIso('2026-11-01T09:00').iso).toBe('2026-11-01T09:00:00-03:00')
  })

  it('nunca gera sufixo Z', () => {
    expect(saoPauloLocalToIso('2026-11-01T23:59').iso).not.toMatch(/Z$/)
  })

  it('representa o instante certo em UTC', () => {
    expect(new Date(saoPauloLocalToIso('2026-11-01T23:30').iso as string).toISOString()).toBe(
      '2026-11-02T02:30:00.000Z',
    )
  })

  it.each(['Asia/Tokyo', 'UTC', 'America/New_York'])('independe do fuso do navegador: %s', (tz) => {
    process.env.TZ = tz
    expect(saoPauloLocalToIso('2026-11-01T09:00').iso).toBe('2026-11-01T09:00:00-03:00')
  })

  it('usa o offset vigente na data, sem -03:00 fixo', () => {
    // Horário de verão, extinto em 2019.
    expect(saoPauloLocalToIso('2018-12-01T12:00').iso).toBe('2018-12-01T12:00:00-02:00')
    expect(saoPauloLocalToIso('2018-07-01T12:00').iso).toBe('2018-07-01T12:00:00-03:00')
  })

  it.each(['2018-11-04T00:00', '2018-11-04T00:30', '2018-11-04T00:59'])(
    'recusa o horário que o relógio pulou no início do horário de verão, sem deslocar: %s',
    (value) => {
      expect(saoPauloLocalToIso(value)).toEqual({ issue: 'nonexistent' })
    },
  )

  it('aceita as bordas da hora pulada', () => {
    expect(saoPauloLocalToIso('2018-11-03T23:59').iso).toBe('2018-11-03T23:59:00-03:00')
    expect(saoPauloLocalToIso('2018-11-04T01:00').iso).toBe('2018-11-04T01:00:00-02:00')
  })

  it.each(['2019-02-16T23:00', '2019-02-16T23:30', '2019-02-16T23:59'])(
    'recusa o horário repetido na saída do horário de verão: %s',
    (value) => {
      expect(saoPauloLocalToIso(value)).toEqual({ issue: 'ambiguous' })
    },
  )

  it('aceita as bordas da hora repetida', () => {
    expect(saoPauloLocalToIso('2019-02-16T22:59').iso).toBe('2019-02-16T22:59:00-02:00')
    expect(saoPauloLocalToIso('2019-02-17T00:00').iso).toBe('2019-02-17T00:00:00-03:00')
  })

  it.each(['Asia/Tokyo', 'UTC', 'America/New_York'])(
    'a regra do horário pulado também independe do navegador: %s',
    (tz) => {
      process.env.TZ = tz
      expect(saoPauloLocalToIso('2018-11-04T00:30')).toEqual({ issue: 'nonexistent' })
    },
  )

  it.each(['', '2026-11-01', '2026-11-01 09:00', '2026-13-01T09:00', '2026-02-30T09:00'])(
    'recusa %j',
    (value) => {
      expect(saoPauloLocalToIso(value)).toEqual({ issue: 'invalid' })
    },
  )
})

describe('nowInSaoPaulo', () => {
  it('converte o instante para o formato do campo', () => {
    expect(nowInSaoPaulo(new Date('2026-10-30T18:14:30Z'))).toBe('2026-10-30T15:14')
  })

  it('vira o dia junto com São Paulo, não com UTC', () => {
    expect(nowInSaoPaulo(new Date('2026-11-01T01:30:00Z'))).toBe('2026-10-31T22:30')
  })

  it('volta como o mesmo instante', () => {
    const now = new Date('2026-10-30T18:14:00Z')
    expect(new Date(saoPauloLocalToIso(nowInSaoPaulo(now)).iso as string).getTime()).toBe(now.getTime())
  })
})
