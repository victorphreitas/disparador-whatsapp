import type { UploadResult } from '@/api/campaigns'

import {
  canEnterStep,
  currentUploadKey,
  initialWizardState,
  isUploadCurrent,
  type WizardAction,
  type WizardCsv,
  wizardReducer,
  type WizardState,
} from './wizardReducer'

const DETAILS = { ...initialWizardState().details, name: 'Bodytech' }
const RESULT: UploadResult = {
  total: 10,
  valid: 8,
  skipped: 2,
  removed: 0,
  recipients_version: 1,
  by_reason: {},
  sample_invalid: [],
}

function csv(headers = ['telefone', 'nome', 'opt_in'], name = 'a.csv'): WizardCsv {
  return { file: new File(['x'], name, { lastModified: 1 }), headers, rows: [], allRows: [] }
}

type Step = WizardAction | ((state: WizardState) => WizardAction)

function run(steps: Step[], state = initialWizardState()): WizardState {
  return steps.reduce(
    (current, step) => wizardReducer(current, typeof step === 'function' ? step(current) : step),
    state,
  )
}

/** Upload do arquivo e do mapeamento que estão no estado. */
function uploaded(result = RESULT): Step {
  return (state) => ({ type: 'UPLOAD_DONE', result, signature: currentUploadKey(state) as string })
}

const SAVED: WizardAction = { type: 'CAMPAIGN_SAVED', campaignId: 7, details: DETAILS }
const TEMPLATE: WizardAction = {
  type: 'UPDATE_MAPPING',
  mapping: { template: { mode: 'fixed', templateId: 3 } },
}

/** Campanha salva, arquivo e mapeamento prontos, validado e na Tela 3. */
function reviewState() {
  return run([
    SAVED,
    { type: 'SET_CSV', csv: csv() },
    TEMPLATE,
    { type: 'GO_TO', step: 2 },
    uploaded(),
    { type: 'GO_TO', step: 3 },
  ])
}

describe('pré-condições para avançar', () => {
  it('não entra na Tela 2 sem campanha ou sem arquivo', () => {
    expect(run([{ type: 'GO_TO', step: 2 }]).step).toBe(1)
    expect(run([SAVED, { type: 'GO_TO', step: 2 }]).step).toBe(1)
    expect(run([{ type: 'SET_CSV', csv: csv() }, { type: 'GO_TO', step: 2 }]).step).toBe(1)
  })

  it('não entra na Tela 3 sem validar', () => {
    const state = run([SAVED, { type: 'SET_CSV', csv: csv() }, { type: 'GO_TO', step: 2 }])
    expect(wizardReducer(state, { type: 'GO_TO', step: 3 }).step).toBe(2)
  })

  it('não entra na Tela 3 com zero válidos', () => {
    const state = run([
      SAVED,
      { type: 'SET_CSV', csv: csv() },
      TEMPLATE,
      { type: 'GO_TO', step: 2 },
      uploaded({ ...RESULT, valid: 0, skipped: 10 }),
      { type: 'GO_TO', step: 3 },
    ])
    expect(state.step).toBe(2)
  })

  it('caminho completo chega à Tela 3', () => {
    expect(reviewState().step).toBe(3)
  })
})

describe('voltar preserva o estado', () => {
  it('mantém campanha, arquivo, mapeamento, validação e agendamento', () => {
    const schedule = { mode: 'scheduled', localDateTime: '2026-11-01T09:00' } as const
    const before = run([{ type: 'SET_SCHEDULE', schedule }], reviewState())

    const back = run([{ type: 'GO_TO', step: 2 }, { type: 'GO_TO', step: 1 }], before)

    expect(back).toEqual({ ...before, step: 1 })
    expect(isUploadCurrent(back)).toBe(true)
  })

  it('volta e avança de novo sem revalidar se nada mudou', () => {
    const state = run([{ type: 'GO_TO', step: 1 }, { type: 'GO_TO', step: 3 }], reviewState())
    expect(state.step).toBe(3)
  })

  it('edição de dados na Tela 1 não apaga o campaignId', () => {
    const details = { ...DETAILS, name: 'Outro nome' }
    const state = run([{ type: 'SET_DETAILS', details }], reviewState())
    expect(state.campaignId).toBe(7)
    expect(state.savedDetails).toEqual(DETAILS)
    expect(state.details).toEqual(details)
  })
})

describe('relatório desatualizado', () => {
  it('mudar o mapeamento obriga a validar de novo', () => {
    const state = run(
      [{ type: 'GO_TO', step: 2 }, { type: 'UPDATE_MAPPING', mapping: { name: null } }],
      reviewState(),
    )
    expect(isUploadCurrent(state)).toBe(false)
    expect(canEnterStep(state, 3)).toBe(false)
  })

  it('trocar o arquivo obriga a validar de novo, mesmo com as mesmas colunas', () => {
    const state = run(
      [{ type: 'GO_TO', step: 1 }, { type: 'SET_CSV', csv: csv(undefined, 'corrigido.csv') }],
      reviewState(),
    )
    expect(canEnterStep(state, 3)).toBe(false)
  })

  it('mudar o desfecho de um botão também conta', () => {
    const state = run(
      [{ type: 'UPDATE_MAPPING', mapping: { outcomes: { '0': 'photos' } } }],
      reviewState(),
    )
    expect(isUploadCurrent(state)).toBe(false)
  })

  it('volta a valer depois de validar de novo', () => {
    const state = run(
      [
        { type: 'GO_TO', step: 2 },
        { type: 'UPDATE_MAPPING', mapping: { name: null } },
        uploaded(),
      ],
      reviewState(),
    )
    expect(canEnterStep(state, 3)).toBe(true)
  })
})

describe('validade do relatório', () => {
  it('escolher arquivo de novo exige validar, mesmo com nome, tamanho e data iguais', () => {
    const state = run([{ type: 'GO_TO', step: 1 }, { type: 'SET_CSV', csv: csv() }], reviewState())

    expect(isUploadCurrent(state)).toBe(false)
    expect(canEnterStep(state, 3)).toBe(false)
    expect(state.lastUpload?.result).toEqual(RESULT)
  })

  it('o que mudou durante o envio não conta como validado', () => {
    const sent = run([SAVED, { type: 'SET_CSV', csv: csv() }, TEMPLATE, { type: 'GO_TO', step: 2 }])
    const signature = currentUploadKey(sent) as string
    const state = run(
      [
        { type: 'UPDATE_MAPPING', mapping: { name: null } },
        { type: 'UPLOAD_DONE', result: RESULT, signature },
      ],
      sent,
    )

    expect(state.lastUpload?.result).toEqual(RESULT)
    expect(isUploadCurrent(state)).toBe(false)
    expect(canEnterStep(state, 3)).toBe(false)
  })

  it('arquivo com os mesmos metadados tem outra identidade', () => {
    const first = run([SAVED, { type: 'SET_CSV', csv: csv() }, TEMPLATE])
    const second = run([{ type: 'SET_CSV', csv: csv() }], first)

    expect(currentUploadKey(second)).not.toBe(currentUploadKey(first))
  })

  it('resposta antiga chega depois de trocar o arquivo: guarda o resultado, não autoriza', () => {
    const sent = run([
      SAVED,
      { type: 'SET_CSV', csv: csv() },
      TEMPLATE,
      { type: 'GO_TO', step: 2 },
      { type: 'UPLOAD_STARTED' },
    ])
    const signature = currentUploadKey(sent) as string
    const state = run(
      [
        { type: 'SET_CSV', csv: csv() },
        { type: 'UPLOAD_DONE', result: RESULT, signature },
      ],
      sent,
    )

    expect(state.uploading).toBe(false)
    expect(state.lastUpload?.result).toEqual(RESULT)
    expect(canEnterStep(state, 3)).toBe(false)
  })

  it('a chave muda com a campanha', () => {
    const state = run([SAVED, { type: 'SET_CSV', csv: csv() }, TEMPLATE])

    expect(currentUploadKey({ ...state, campaignId: 8 })).not.toBe(currentUploadKey(state))
  })

  it('não entra na Tela 3 com validação em andamento, nem com relatório atual', () => {
    const state = run([{ type: 'GO_TO', step: 2 }, { type: 'UPLOAD_STARTED' }], reviewState())

    expect(isUploadCurrent(state)).toBe(true)
    expect(canEnterStep(state, 3)).toBe(false)
  })

  it('falha do envio mais novo invalida o relatório de outro envio', () => {
    const base = run([{ type: 'GO_TO', step: 2 }], reviewState())
    const original = base.mapping
    const failed = run(
      [
        { type: 'UPDATE_MAPPING', mapping: { name: null } },
        { type: 'UPLOAD_STARTED' },
        (state) => ({ type: 'UPLOAD_FAILED', signature: currentUploadKey(state) as string }),
        { type: 'UPDATE_MAPPING', mapping: original },
      ],
      base,
    )

    expect(failed.uploading).toBe(false)
    expect(isUploadCurrent(failed)).toBe(false)
  })

  it('falha ao repetir o mesmo envio mantém o relatório', () => {
    const base = run([{ type: 'GO_TO', step: 2 }], reviewState())
    const state = run(
      [
        { type: 'UPLOAD_STARTED' },
        (current) => ({ type: 'UPLOAD_FAILED', signature: currentUploadKey(current) as string }),
      ],
      base,
    )

    expect(isUploadCurrent(state)).toBe(true)
  })

  it('não entra na Tela 3 com a Tela 1 alterada e não salva', () => {
    const changed = { ...reviewState(), step: 2 as const, details: { ...DETAILS, name: 'Outro' } }

    expect(canEnterStep(changed, 3)).toBe(false)
  })
})

describe('troca de arquivo', () => {
  it('mantém o que ainda existe e sugere o que sumiu', () => {
    const state = run([
      { type: 'SET_CSV', csv: csv(['fone', 'nome', 'loja']) },
      { type: 'UPDATE_MAPPING', mapping: { phone: 'fone', name: 'loja', attributes: ['nome'] } },
      { type: 'SET_CSV', csv: csv(['celular', 'loja'], 'b.csv') },
    ])
    expect(state.mapping).toMatchObject({ phone: 'celular', name: 'loja', attributes: [] })
  })
})

describe('restaurar e recomeçar', () => {
  const snapshot = {
    campaignId: 7,
    details: DETAILS,
    savedDetails: DETAILS,
    mapping: initialWizardState().mapping,
    schedule: { mode: 'now' },
  } as const

  it('com validação salva reabre na Tela 3, sem arquivo', () => {
    const state = run([
      {
        type: 'RESTORE',
        snapshot: { ...snapshot, lastUpload: { signature: null, result: RESULT } },
      },
    ])
    expect(state).toMatchObject({ step: 3, campaignId: 7, csv: null })
  })

  it('sem validação reabre na Tela 1', () => {
    const state = run([{ type: 'RESTORE', snapshot: { ...snapshot, lastUpload: null } }])
    expect(state).toMatchObject({ step: 1, campaignId: 7, csv: null })
  })

  it('RESET limpa tudo, inclusive o campaignId', () => {
    expect(wizardReducer(reviewState(), { type: 'RESET' })).toEqual(initialWizardState())
  })
})

describe('alterações não salvas na Tela 1', () => {
  it('bloqueiam a Tela 2 até o Continuar gravar', () => {
    const saved = run([SAVED, { type: 'SET_CSV', csv: csv() }])
    expect(canEnterStep(saved, 2)).toBe(true)

    const edited = run([{ type: 'SET_DETAILS', details: { ...DETAILS, name: 'Outro' } }], saved)
    expect(canEnterStep(edited, 2)).toBe(false)
  })
})
