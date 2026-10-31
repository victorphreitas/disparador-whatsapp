import type { UploadResult } from '@/api/campaigns'

import { isWarningCode, reasonLabel } from '../reasons'
import { hasMultipleReasons, maskPhonesIn, splitReasons } from './report'

const CODES = [
  'INVALID_PHONE',
  'NO_OPT_IN',
  'SUPPRESSED',
  'DUPLICATE_IN_CAMPAIGN',
  'TEMPLATE_NOT_FOUND',
  'TEMPLATE_NOT_APPROVED',
  'TEMPLATE_CATEGORY_UNSUPPORTED',
  'PARAM_COUNT_MISMATCH',
  'PARAM_EMPTY',
  'HEADER_MEDIA_MISSING',
  'FREQUENCY_CAP',
  'PARAM_SANITIZED',
]

describe('motivos', () => {
  it('os 12 códigos têm texto em português', () => {
    for (const code of CODES) expect(reasonLabel(code)).not.toBe(code)
  })

  it('código novo aparece como veio', () => {
    expect(reasonLabel('CODIGO_NOVO')).toBe('CODIGO_NOVO')
  })

  it('só PARAM_SANITIZED é aviso', () => {
    expect(CODES.filter(isWarningCode)).toEqual(['PARAM_SANITIZED'])
  })

  it('separa avisos de erros e ignora zeros', () => {
    const { errors, warnings } = splitReasons({ NO_OPT_IN: 2, PARAM_SANITIZED: 3, SUPPRESSED: 0 })

    expect(errors.map(({ code }) => code)).toEqual(['NO_OPT_IN'])
    expect(warnings).toEqual([{ code: 'PARAM_SANITIZED', label: reasonLabel('PARAM_SANITIZED'), count: 3 }])
  })

  it('ordena por quantidade e, no empate, pelo texto', () => {
    const { errors } = splitReasons({ SUPPRESSED: 1, INVALID_PHONE: 1, NO_OPT_IN: 5 })

    expect(errors.map(({ code }) => code)).toEqual(['NO_OPT_IN', 'SUPPRESSED', 'INVALID_PHONE'])
  })

  it('percebe quando uma linha somou mais de um motivo', () => {
    const base: UploadResult = {
      total: 2,
      valid: 1,
      skipped: 1,
      removed: 0,
      recipients_version: 1,
      by_reason: { NO_OPT_IN: 1, PARAM_SANITIZED: 4 },
      sample_invalid: [],
    }

    expect(hasMultipleReasons(base)).toBe(false)
    expect(hasMultipleReasons({ ...base, by_reason: { NO_OPT_IN: 1, SUPPRESSED: 1 } })).toBe(true)
  })
})

describe('maskPhonesIn', () => {
  it('mascara telefone repetido na mensagem', () => {
    expect(maskPhonesIn("opt-in inválido: '5521997436706'.")).toBe("opt-in inválido: '5521*****6706'.")
    expect(maskPhonesIn("opt-in inválido: '(21) 99743-6706'.")).not.toContain('99743')
  })

  it('não mexe em texto comum', () => {
    expect(maskPhonesIn("opt-in inválido: 'talvez'.")).toBe("opt-in inválido: 'talvez'.")
    expect(maskPhonesIn('O contato recebeu marketing há menos de 7 dia(s).')).toContain('7 dia(s)')
  })
})
