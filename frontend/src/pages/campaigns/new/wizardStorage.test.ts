import type { UploadResult } from '@/api/campaigns'

import { initialWizardState, STALE_UPLOAD, type WizardState } from './wizardReducer'
import { clearWizard, loadWizard, saveWizard } from './wizardStorage'

const USER_ID = 1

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
    saveWizard(USER_ID, initialWizardState())
    expect(loadWizard(USER_ID)).toBeNull()
  })

  describe('criação em aberto (D38)', () => {
    const KEY = '3f2b8a6e-1c4d-4e7a-9b10-5d6e7f8a9b0c'
    const opening = (overrides: Partial<WizardState> = {}) =>
      state({ campaignId: null, creationKey: KEY, ...overrides })

    it('guarda a chave antes de a campanha existir, com o que foi digitado', () => {
      const details = { ...initialWizardState().details, name: 'Maio' }
      saveWizard(USER_ID, opening({ details }))

      expect(loadWizard(USER_ID)).toMatchObject({ campaignId: null, creationKey: KEY, details })
    })

    it('a chave não vale para outra conta, que apaga o que era da anterior', () => {
      saveWizard(USER_ID, opening())

      expect(loadWizard(USER_ID + 1)).toBeNull()
      expect(sessionStorage.getItem('disparador.nova_campanha')).toBeNull()
      expect(loadWizard(USER_ID)).toBeNull()
    })

    it('o dono é só o id: nem e-mail nem token entram no armazenamento', () => {
      saveWizard(USER_ID, opening())

      expect(JSON.parse(sessionStorage.getItem('disparador.nova_campanha') as string)).toMatchObject({
        version: 3,
        owner: USER_ID,
      })
    })

    it.each([['vazia', ''], ['que não é UUID', 'abc'], ['número', 7], ['ausente', undefined]])(
      'chave %s sem campanha não restaura nada',
      (_, creationKey) => {
        const { details, mapping, schedule } = state()
        sessionStorage.setItem(
          'disparador.nova_campanha',
          JSON.stringify({
            version: 3,
            owner: USER_ID,
            snapshot: { campaignId: null, creationKey, details, mapping, schedule, lastUpload: null },
          }),
        )

        expect(loadWizard(USER_ID)).toBeNull()
      },
    )

    it('adotada a campanha, a chave some do que fica guardado', () => {
      saveWizard(USER_ID, opening({ campaignId: 7, creationKey: null }))

      expect(loadWizard(USER_ID)).toMatchObject({ campaignId: 7, creationKey: null })
    })
  })

  it('devolve o que foi salvo', () => {
    saveWizard(USER_ID, state({ schedule: { mode: 'scheduled', localDateTime: '2026-11-01T09:00' } }))
    expect(loadWizard(USER_ID)).toMatchObject({
      campaignId: 7,
      schedule: { mode: 'scheduled', localDateTime: '2026-11-01T09:00' },
    })
  })

  it('a recusa do horário sobrevive à recarga; valor inválido vale como nenhuma', () => {
    saveWizard(USER_ID, state({ refusedSchedule: '2026-11-01T09:00' }))
    expect(loadWizard(USER_ID)?.refusedSchedule).toBe('2026-11-01T09:00')

    const { campaignId } = state()
    sessionStorage.setItem(
      'disparador.nova_campanha',
      JSON.stringify({ version: 3, owner: USER_ID, snapshot: { campaignId, refusedSchedule: 123 } }),
    )
    expect(loadWizard(USER_ID)?.refusedSchedule).toBeNull()
  })

  it('nunca grava o CSV nem as linhas inválidas', () => {
    const csv = {
      file: new File(['21988887777;Ana'], 'lista.csv'),
      headers: ['telefone', 'nome'],
      rows: [['21988887777', 'Ana']],
      allRows: [['21988887777', 'Ana']],
    }
    saveWizard(USER_ID, state({ csv, lastUpload: { signature: 'x', result: RESULT } }))

    const raw = sessionStorage.getItem('disparador.nova_campanha') ?? ''
    expect(raw).not.toContain('21988887777')
    expect(raw).not.toContain('21999998888')
    expect(raw).not.toContain('lista.csv')
    expect(loadWizard(USER_ID)?.lastUpload?.result).toEqual({ ...RESULT, sample_invalid: [] })
  })

  it('relatório válido volta sem assinatura; vencido ou com envio em andamento volta vencido', () => {
    const lastUpload = { signature: 'x', result: RESULT }
    const current = state({
      lastUpload: { ...lastUpload, signature: null },
      reviewedRecipientsVersion: 1,
    })

    saveWizard(USER_ID, current)
    expect(loadWizard(USER_ID)?.lastUpload?.signature).toBeNull()

    saveWizard(USER_ID, { ...current, uploading: true })
    expect(loadWizard(USER_ID)?.lastUpload?.signature).toBe(STALE_UPLOAD)

    saveWizard(USER_ID, state({ lastUpload }))
    expect(loadWizard(USER_ID)?.lastUpload?.signature).toBe(STALE_UPLOAD)
  })

  it('falha de revalidação sobrevive à recarga e o relatório volta vencido', () => {
    saveWizard(USER_ID, state({
      lastUpload: { signature: STALE_UPLOAD, result: RESULT, retryFailed: true },
      reviewedRecipientsVersion: null,
    }))

    expect(loadWizard(USER_ID)?.lastUpload).toMatchObject({ signature: STALE_UPLOAD, retryFailed: true })
  })

  it('falha registrada vence uma assinatura válida adulterada no navegador', () => {
    saveWizard(USER_ID, state({ lastUpload: { signature: null, result: RESULT }, reviewedRecipientsVersion: 1 }))
    const raw = JSON.parse(sessionStorage.getItem('disparador.nova_campanha') ?? '{}') as {
      snapshot: { lastUpload: Record<string, unknown> }
    }
    raw.snapshot.lastUpload.retryFailed = true
    sessionStorage.setItem('disparador.nova_campanha', JSON.stringify(raw))

    expect(loadWizard(USER_ID)?.lastUpload?.signature).toBe(STALE_UPLOAD)
  })

  it('ignora conteúdo corrompido ou de outra versão', () => {
    sessionStorage.setItem('disparador.nova_campanha', '{quebrado')
    expect(loadWizard(USER_ID)).toBeNull()

    sessionStorage.setItem('disparador.nova_campanha', JSON.stringify({ version: 99, snapshot: {} }))
    expect(loadWizard(USER_ID)).toBeNull()
  })

  it('guarda as versões revisadas e nada do que veio do servidor', () => {
    saveWizard(USER_ID,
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

    expect(loadWizard(USER_ID)).toMatchObject({ reviewedRecipientsVersion: 4, reviewedConfigVersion: 2 })
    expect(sessionStorage.getItem('disparador.nova_campanha')).not.toContain('recipientsVersion')
  })

  it('relatório vencido guarda a versão para explicar a divergência, sem autorizar', () => {
    saveWizard(USER_ID,
      state({ lastUpload: { signature: 'x', result: RESULT }, reviewedRecipientsVersion: 4 }),
    )

    expect(loadWizard(USER_ID)).toMatchObject({
      reviewedRecipientsVersion: 4,
      lastUpload: { signature: STALE_UPLOAD },
    })
  })

  it('guarda a versão-base e os desfechos gravados', () => {
    saveWizard(USER_ID, state({ baseConfigVersion: 3, savedOutcomes: { '1': 'opt_out' } }))

    expect(loadWizard(USER_ID)).toMatchObject({ baseConfigVersion: 3, savedOutcomes: { '1': 'opt_out' } })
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
        version: 3,
        owner: USER_ID,
        snapshot: { campaignId, details, savedDetails, mapping, schedule, lastUpload: null, ...snapshot },
      }),
    )

    expect(loadWizard(USER_ID)).toMatchObject({ baseConfigVersion: null, savedOutcomes: null })
  })

  it.each([1, 2])('formato %i, sem dono, não é restaurado e some do navegador', (version) => {
    const { campaignId, details, savedDetails, mapping, schedule } = state()
    sessionStorage.setItem(
      'disparador.nova_campanha',
      JSON.stringify({
        version,
        snapshot: { campaignId, details, savedDetails, mapping, schedule, lastUpload: null },
      }),
    )

    expect(loadWizard(USER_ID)).toBeNull()
    expect(sessionStorage.getItem('disparador.nova_campanha')).toBeNull()
  })

  it('clearWizard remove o rascunho', () => {
    saveWizard(USER_ID, state())
    clearWizard()
    expect(loadWizard(USER_ID)).toBeNull()
  })
})
