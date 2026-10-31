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
    const current = { ...state({ lastUpload: { ...lastUpload, signature: null } }) }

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

  it('clearWizard remove o rascunho', () => {
    saveWizard(state())
    clearWizard()
    expect(loadWizard()).toBeNull()
  })
})
