import {
  formatBRL,
  formatDateTime,
  formatPercent,
  formatPhone,
  formatUSD,
  maskPhone,
} from './format'

// Intl separa moeda e valor com espaço não separável.
const normalize = (text: string) => text.replace(/ /g, ' ')

describe('formatDateTime', () => {
  it('converte UTC para America/Sao_Paulo', () => {
    expect(formatDateTime('2026-10-30T14:31:00Z')).toBe('30/10/2026, 11:31')
  })

  it('vira o dia quando o horário local ainda é de ontem', () => {
    expect(formatDateTime('2026-10-31T01:00:00Z')).toBe('30/10/2026, 22:00')
  })

  it('devolve travessão para vazio ou inválido', () => {
    expect(formatDateTime(null)).toBe('—')
    expect(formatDateTime('não é data')).toBe('—')
  })
})

describe('moedas', () => {
  it('formata USD preservando fração de centavo', () => {
    expect(normalize(formatUSD(1234.5))).toBe('US$ 1.234,50')
    expect(normalize(formatUSD(0.0068))).toBe('US$ 0,0068')
  })

  it('formata BRL', () => {
    expect(normalize(formatBRL(1234.5))).toBe('R$ 1.234,50')
  })

  it('zero é valor, não vazio', () => {
    expect(normalize(formatBRL(0))).toBe('R$ 0,00')
    expect(formatUSD(null)).toBe('—')
  })
})

describe('formatPercent', () => {
  it('recebe fração', () => {
    expect(formatPercent(0.123)).toBe('12,3%')
    expect(formatPercent(1)).toBe('100%')
    expect(formatPercent(0)).toBe('0%')
    expect(formatPercent(undefined)).toBe('—')
  })
})

describe('telefones', () => {
  it('mascara o miolo', () => {
    expect(maskPhone('5521997436706')).toBe('5521*****6706')
    expect(maskPhone('552197436706')).toBe('5521****6706')
    expect(maskPhone('+55 (21) 99743-6706')).toBe('5521*****6706')
  })

  it('não vaza número curto', () => {
    expect(maskPhone('12345678')).toBe('****5678')
  })

  it('formata celular e fixo BR', () => {
    expect(formatPhone('5521997436706')).toBe('(21) 99743-6706')
    expect(formatPhone('552133334444')).toBe('(21) 3333-4444')
  })

  it('não inventa formato para número estrangeiro', () => {
    expect(formatPhone('14155552671')).toBe('14155552671')
    expect(formatPhone('447911123456')).toBe('447911123456')
  })
})
