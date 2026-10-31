import type { UploadResult } from '@/api/campaigns'

import { initialWizardState, STALE_UPLOAD, type WizardState } from './wizardReducer'
import { clearWizard, loadWizard, saveWizard } from './wizardStorage'

const RESULT: UploadResult = {
  total: 2,
  valid: 1,
  skipped: 1,
  removed: 0,
  recipients_version: 1,
  by_reason: { NO_OPT_IN: 1 },
  sample_invalid: [{ row: 2, phone: '21999998888', errors: [] }],
}

function state(overrides: Partial<WizardState> = {}): WizardState {
  return { ...initialWizardState(), campaignId: 7, ...overrides }
}

afterEach(() => clearWizard())

describe('wizardStorage', () => {
  it('não guarda nada antes de a campanha existir', () => {
    saveWizard(initialWizardState())
    expect(loadWizard()).toBeNull()
  })

  it('devolve o que foi salvo', () => {
    saveWizard(state({ schedule: { mode: 'scheduled', localDateTime: '2026-11-01T09:00' } }))
    expect(loadWizard()).toMatchObject({
      campaignId: 7,
      schedule: { mode: 'scheduled', localDateTime: '2026-11-01T09:00' },
    })
  })

  it('a recusa do horário sobrevive à recarga; valor inválido vale como nenhuma', () => {
    saveWizard(state({ refusedSchedule: '2026-11-01T09:00' }))
    expect(loadWizard()?.refusedSchedule).toBe('2026-11-01T09:00')

    const { campaignId } = state()
    sessionStorage.setItem(
      'disparador.nova_campanha',
      JSON.stringify({ version: 2, snapshot: { campaignId, refusedSchedule: 123 } }),
    )
    expect(loadWizard()?.refusedSchedule).toBeNull()
  })

  it('nunca grava o CSV nem as linhas inválidas', () => {
    const csv = {
      file: new File(['21988887777;Ana'], 'lista.csv'),
      headers: ['telefone', 'nome'],
      rows: [['21988887777', 'Ana']],
      allRows: [['21988887777', 'Ana']],
    }
    saveWizard(state({ csv, lastUpload: { signature: 'x', result: RESULT } }))

    const raw = sessionStorage.getItem('disparador.nova_campanha') ?? ''
    expect(raw).not.toContain('21988887777')
    expect(raw).not.toContain('21999998888')
    expect(raw).not.toContain('lista.csv')
    expect(loadWizard()?.lastUpload?.result).toEqual({ ...RESULT, sample_invalid: [] })
  })

  it('relatório válido volta sem assinatura; vencido ou com envio em andamento volta vencido', () => {
    const lastUpload = { signature: 'x', result: RESULT }
    const current = state({
      lastUpload: { ...lastUpload, signature: null },
      reviewedRecipientsVersion: 1,
    })

    saveWizard(current)
    expect(loadWizard()?.lastUpload?.signature).toBeNull()

    saveWizard({ ...current, uploading: true })
    expect(loadWizard()?.lastUpload?.signature).toBe(STALE_UPLOAD)

    saveWizard(state({ lastUpload }))
    expect(loadWizard()?.lastUpload?.signature).toBe(STALE_UPLOAD)
  })

  it('ignora conteúdo corrompido ou de outra versão', () => {
    sessionStorage.setItem('disparador.nova_campanha', '{quebrado')
    expect(loadWizard()).toBeNull()

    sessionStorage.setItem('disparador.nova_campanha', JSON.stringify({ version: 99, snapshot: {} }))
    expect(loadWizard()).toBeNull()
  })

  it('guarda as versões revisadas e nada do que veio do servidor', () => {
    saveWizard(
      state({
        lastUpload: { signature: null, result: RESULT },
        reviewedRecipientsVersion: 4,
        reviewedConfigVersion: 2,
        server: {
          id: 7,
          status: 'draft',
          recipientsVersion: 4,
          configVersion: 2,
          details: initialWizardState().details,
          outcomes: {},
        },
      }),
    )

    expect(loadWizard()).toMatchObject({ reviewedRecipientsVersion: 4, reviewedConfigVersion: 2 })
    expect(sessionStorage.getItem('disparador.nova_campanha')).not.toContain('recipientsVersion')
  })

  it('relatório vencido guarda a versão para explicar a divergência, sem autorizar', () => {
    saveWizard(
      state({ lastUpload: { signature: 'x', result: RESULT }, reviewedRecipientsVersion: 4 }),
    )

    expect(loadWizard()).toMatchObject({
      reviewedRecipientsVersion: 4,
      lastUpload: { signature: STALE_UPLOAD },
    })
  })

  it('guarda a versão-base e os desfechos gravados', () => {
    saveWizard(state({ baseConfigVersion: 3, savedOutcomes: { '1': 'opt_out' } }))

    expect(loadWizard()).toMatchObject({ baseConfigVersion: 3, savedOutcomes: { '1': 'opt_out' } })
  })

  it.each([
    ['versão texto', { baseConfigVersion: '3' }],
    ['versão negativa', { baseConfigVersion: -1 }],
    ['desfechos em lista', { savedOutcomes: [] }],
    ['desfechos nulos', { savedOutcomes: null }],
  ])('base inválida vira ausente: %s', (_, snapshot) => {
    const { campaignId, details, savedDetails, mapping, schedule } = state()
    sessionStorage.setItem(
      'disparador.nova_campanha',
      JSON.stringify({
        version: 2,
        snapshot: { campaignId, details, savedDetails, mapping, schedule, lastUpload: null, ...snapshot },
      }),
    )

    expect(loadWizard()).toMatchObject({ baseConfigVersion: null, savedOutcomes: null })
  })

  it('formato antigo é migrado: retoma os dados, sem nada revisado', () => {
    const { campaignId, details, savedDetails, mapping, schedule } = state()
    const lastUpload = { signature: null, result: { ...RESULT, sample_invalid: [] } }
    sessionStorage.setItem(
      'disparador.nova_campanha',
      JSON.stringify({
        version: 1,
        snapshot: { campaignId, details, savedDetails, mapping, schedule, lastUpload },
      }),
    )

    expect(loadWizard()).toMatchObject({
      campaignId: 7,
      reviewedRecipientsVersion: null,
      reviewedConfigVersion: null,
      baseConfigVersion: null,
      savedOutcomes: null,
      lastUpload: { signature: STALE_UPLOAD },
    })
  })

  it.each([['texto'], [-1], [1.5], [null], [true]])('versão guardada inválida (%s) vale como nunca revisada', (value) => {
    saveWizard(state({ lastUpload: { signature: null, result: RESULT }, reviewedRecipientsVersion: 1 }))
    const stored = JSON.parse(sessionStorage.getItem('disparador.nova_campanha') as string) as {
      snapshot: Record<string, unknown>
    }
    stored.snapshot.reviewedRecipientsVersion = value
    stored.snapshot.reviewedConfigVersion = value
    sessionStorage.setItem('disparador.nova_campanha', JSON.stringify(stored))

    expect(loadWizard()).toMatchObject({
      reviewedRecipientsVersion: null,
      reviewedConfigVersion: null,
      lastUpload: { signature: STALE_UPLOAD },
    })
  })

  it('clearWizard remove o rascunho', () => {
    saveWizard(state())
    clearWizard()
    expect(loadWizard()).toBeNull()
  })
})
