import type { UploadResult } from '@/api/campaigns'

import { rowEligibility } from './rowEligibility'

const HEADERS = ['telefone', 'nome']
const ROWS = [
  ['5521900000001', 'Ana'],
  ['5521900000002', 'Bia'],
  ['5521900000003', 'Caio'],
]
const csv = { headers: HEADERS, allRows: ROWS }
const NO_OPT_IN = [{ code: 'NO_OPT_IN', message: 'Sem opt-in.', level: 'error' as const }]

function result(overrides: Partial<UploadResult> = {}): UploadResult {
  return {
    total: 3,
    valid: 2,
    skipped: 1,
    removed: 0,
    recipients_version: 1,
    by_reason: { NO_OPT_IN: 1 },
    sample_invalid: [{ row: 3, phone: '5521900000002', errors: NO_OPT_IN }],
    ...overrides,
  }
}

describe('rowEligibility', () => {
  it('sem relatório atual, não diz nada', () => {
    expect(rowEligibility(csv, 'telefone', 0, null)).toEqual({ kind: 'unvalidated' })
  })

  it('casa a linha pelo número e pelo telefone', () => {
    expect(rowEligibility(csv, 'telefone', 1, result())).toEqual({ kind: 'excluded', errors: NO_OPT_IN })
  })

  it('amostra completa: linha fora dela é elegível', () => {
    expect(rowEligibility(csv, 'telefone', 0, result())).toEqual({ kind: 'eligible' })
  })

  it('sem exclusões, toda linha do mesmo arquivo é elegível', () => {
    const clean = result({ valid: 3, skipped: 0, sample_invalid: [], by_reason: {} })
    expect(rowEligibility(csv, 'telefone', 2, clean)).toEqual({ kind: 'eligible' })
  })

  it('linha em branco no arquivo desloca o número: telefone único ainda identifica a linha', () => {
    const shifted = result({ sample_invalid: [{ row: 4, phone: '5521900000002', errors: NO_OPT_IN }] })
    expect(rowEligibility(csv, 'telefone', 1, shifted)).toEqual({ kind: 'excluded', errors: NO_OPT_IN })
  })

  it('telefone repetido sem número exato: não adivinha', () => {
    const repeated = { headers: HEADERS, allRows: [...ROWS, ['5521900000002', 'Bia de novo']] }
    const report = result({
      total: 4,
      valid: 3,
      sample_invalid: [{ row: 9, phone: '5521900000002', errors: NO_OPT_IN }],
    })
    expect(rowEligibility(repeated, 'telefone', 1, report)).toEqual({ kind: 'unknown' })
  })

  it('amostra incompleta ou recarregada (sem amostra): não afirma elegível', () => {
    expect(rowEligibility(csv, 'telefone', 0, result({ skipped: 2, valid: 1 }))).toEqual({ kind: 'unknown' })
    expect(rowEligibility(csv, 'telefone', 0, result({ sample_invalid: [] }))).toEqual({ kind: 'unknown' })
  })

  it('relatório de outro tamanho de arquivo não vale linha a linha', () => {
    expect(rowEligibility(csv, 'telefone', 0, result({ total: 10 }))).toEqual({ kind: 'unknown' })
  })

  it('sem coluna de telefone, não casa nada', () => {
    expect(rowEligibility(csv, null, 1, result())).toEqual({ kind: 'unknown' })
  })
})
