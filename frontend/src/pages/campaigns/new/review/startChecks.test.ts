import type { Estimate } from '@/api/campaigns'

import { initialWizardState, type WizardState } from '../wizardReducer'
import {
  checkSchedule,
  isNameConfirmed,
  isOutsideWindow,
  startBlockReason,
  templateNames,
} from './startChecks'

const NOW = new Date('2026-11-01T12:00:00Z')
const scheduled = (localDateTime: string) => ({ mode: 'scheduled' as const, localDateTime })

describe('checkSchedule', () => {
  const originalTz = process.env.TZ

  afterEach(() => {
    process.env.TZ = originalTz
  })

  it('enviar agora não leva horário', () => {
    expect(checkSchedule({ mode: 'now' }, NOW)).toEqual({})
  })

  it('agendar vira ISO com offset explícito', () => {
    expect(checkSchedule(scheduled('2026-11-01T09:01'), NOW)).toEqual({
      scheduledAt: '2026-11-01T09:01:00-03:00',
    })
  })

  it('compara por instante: 09:00 em São Paulo é exatamente agora, e agora já passou', () => {
    expect(checkSchedule(scheduled('2026-11-01T09:00'), NOW).message).toMatch('já passou')
  })

  it.each(['Asia/Tokyo', 'UTC', 'America/New_York', 'Pacific/Kiritimati'])(
    'o resultado não muda com o navegador em %s',
    (tz) => {
      process.env.TZ = tz
      expect(checkSchedule(scheduled('2026-11-01T08:59'), NOW).message).toMatch('já passou')
      expect(checkSchedule(scheduled('2026-11-01T09:01'), NOW).scheduledAt).toBe(
        '2026-11-01T09:01:00-03:00',
      )
    },
  )

  it('o que a API recusou continua vencido, mesmo com o relógio local atrasado', () => {
    const refused = '2026-11-01T09:30'

    expect(checkSchedule(scheduled(refused), NOW, refused).message).toMatch('já passou')
    expect(checkSchedule(scheduled('2026-11-01T09:29'), NOW, refused).message).toMatch('já passou')
    expect(checkSchedule(scheduled('2026-11-01T09:31'), NOW, refused).scheduledAt).toBe(
      '2026-11-01T09:31:00-03:00',
    )
    expect(checkSchedule({ mode: 'now' }, NOW, refused)).toEqual({})
  })

  it('sem data pede a data', () => {
    expect(checkSchedule(scheduled(''), NOW).message).toMatch('Escolha a data')
  })

  it('data inválida não vira outra data', () => {
    expect(checkSchedule(scheduled('2026-02-30T09:00'), NOW).scheduledAt).toBeUndefined()
  })

  it('horário inexistente é explicado, e não confundido com passado', () => {
    expect(checkSchedule(scheduled('2018-11-04T00:30'), NOW).message).toMatch('não existe')
  })

  it('horário repetido é explicado', () => {
    expect(checkSchedule(scheduled('2019-02-16T23:30'), NOW).message).toMatch('duas vezes')
  })
})

describe('isOutsideWindow', () => {
  it.each([
    ['2026-11-01T09:59', true],
    ['2026-11-01T10:00', false],
    ['2026-11-01T17:59', false],
    ['2026-11-01T18:00', true],
  ])('%s na janela 10:00–18:00: fora = %s', (local, outside) => {
    expect(isOutsideWindow(local, '10:00', '18:00')).toBe(outside)
  })

  it('sem janela da campanha não afirma nada', () => {
    expect(isOutsideWindow('2026-11-01T03:00', '', '')).toBe(false)
  })
})

describe('isNameConfirmed', () => {
  it('exige o nome exato, sem ligar para espaços nas pontas', () => {
    expect(isNameConfirmed('  Bodytech ', 'Bodytech')).toBe(true)
    expect(isNameConfirmed('Bodytech', ' Bodytech ')).toBe(true)
    expect(isNameConfirmed('bodytech', 'Bodytech')).toBe(false)
    expect(isNameConfirmed('', 'Bodytech')).toBe(false)
  })
})

describe('startBlockReason', () => {
  const ESTIMATE = { valid: 2, budget_ok: true } as Estimate
  const SERVER = {
    id: 7,
    status: 'draft' as const,
    recipientsVersion: 1,
    configVersion: 0,
    details: initialWizardState().details,
    outcomes: {},
  }
  const ready: WizardState = {
    ...initialWizardState(),
    step: 3,
    campaignId: 7,
    server: SERVER,
    baseConfigVersion: 0,
    savedDetails: initialWizardState().details,
    reviewedRecipientsVersion: 1,
    reviewedConfigVersion: 0,
    lastUpload: {
      signature: null,
      result: {
        total: 2,
        valid: 2,
        skipped: 0,
        removed: 0,
        recipients_version: 1,
        by_reason: {},
        sample_invalid: [],
      },
    },
  }
  const fresh = { data: ESTIMATE, isError: false, isFetching: false }

  it('libera quando tudo confere', () => {
    expect(startBlockReason(ready, fresh, {})).toBeNull()
  })

  it.each<[string, Partial<WizardState>, string]>([
    ['configuração sem revisão', { reviewedConfigVersion: null }, 'Confirme a configuração'],
    ['configuração revisada antiga', { reviewedConfigVersion: 5 }, 'Confirme a configuração'],
    ['base atrás do servidor', { baseConfigVersion: null }, 'Confirme a configuração'],
    ['lista revisada antiga', { reviewedRecipientsVersion: 9 }, 'validação dos destinatários'],
    ['recuperação em aberto', { startGuard: 'verifying' }, 'Confira a situação'],
    ['resultado não conferido', { startGuard: 'unverified' }, 'Confira a situação'],
  ])('bloqueia: %s', (_, overrides, reason) => {
    expect(startBlockReason({ ...ready, ...overrides }, fresh, {})).toMatch(reason)
  })

  it.each<[string, Parameters<typeof startBlockReason>[1], string]>([
    ['sem estimativa', { isError: false, isFetching: true }, 'Calculando'],
    ['estimativa sendo refeita', { ...fresh, isFetching: true }, 'Calculando'],
    ['erro na estimativa', { ...fresh, isError: true }, 'não está disponível'],
    ['orçamento', { ...fresh, data: { ...ESTIMATE, budget_ok: false } }, 'teto de orçamento'],
    ['zero válidos', { ...fresh, data: { ...ESTIMATE, valid: 0 } }, 'destinatários válidos'],
    ['contagem divergente', { ...fresh, data: { ...ESTIMATE, valid: 3 } }, 'não confere'],
  ])('bloqueia: %s', (_, estimate, reason) => {
    expect(startBlockReason(ready, estimate, {})).toMatch(reason)
  })

  it('horário inválido bloqueia', () => {
    expect(startBlockReason(ready, fresh, { message: 'Esse horário já passou.' })).toMatch('passou')
  })
})

describe('templateNames', () => {
  const { mapping } = initialWizardState()
  const template = { id: 3, name: 'oferta', language: 'pt_BR' } as Parameters<
    typeof templateNames
  >[2][number]

  it('template fixo mostra nome e idioma', () => {
    const fixed = { ...mapping, template: { mode: 'fixed' as const, templateId: 3 } }
    expect(templateNames(fixed, null, [template])).toBe('oferta (pt_BR)')
  })

  it('template fora da lista de aprovados não some do resumo', () => {
    const fixed = { ...mapping, template: { mode: 'fixed' as const, templateId: 9 } }
    expect(templateNames(fixed, null, [template])).toBe('Template #9')
  })

  it('por coluna, sem o arquivo, diz de onde os templates vêm', () => {
    const column = {
      ...mapping,
      template: { mode: 'column' as const, column: 'modelo', languageColumn: null, defaultTemplateId: null },
    }
    expect(templateNames(column, null, [template])).toBe(
      'Definidos pela coluna "modelo"',
    )
  })
})
