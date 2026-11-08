import type { UploadResult } from '@/api/campaigns'

import type { Recovery } from './wizardRecovery'
import {
  canEnterStep,
  configReview,
  currentUploadKey,
  hasConfigConflict,
  initialWizardState,
  isInterrupted,
  isReadyToStart,
  isUploadCurrent,
  recipientsReview,
  restoreCreation,
  type ServerCampaign,
  STALE_UPLOAD,
  type WizardAction,
  type WizardCsv,
  wizardReducer,
  type WizardState,
  hasPendingConfig,
  hasUnsavedDetails,
  pendingConfigChanges,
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

const SAVED: WizardAction = {
  type: 'CAMPAIGN_SAVED',
  campaignId: 7,
  details: DETAILS,
  config: { configVersion: 0, outcomes: {} },
}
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

function server(overrides: Partial<ServerCampaign> = {}): ServerCampaign {
  return {
    id: 7,
    status: 'draft',
    recipientsVersion: 1,
    configVersion: 0,
    details: DETAILS,
    outcomes: {},
    ...overrides,
  }
}

const seen = (overrides: Partial<ServerCampaign> = {}): WizardAction => ({
  type: 'SERVER_SEEN',
  campaign: server(overrides),
})

const confirmed = (overrides: Partial<ServerCampaign> = {}): WizardAction => ({
  type: 'CONFIG_REVIEWED',
  campaign: server(overrides),
})

/** Na Tela 3, com lista validada e configuração confirmada. */
function approvedState() {
  return run([seen(), confirmed()], reviewState())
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

  // UX-01A.2: antes a falha com o mesmo arquivo e mapeamento mantinha o relatório liberando a revisão.
  it('falha ao repetir o mesmo envio deixa o relatório só para consulta e bloqueia a revisão', () => {
    const base = run([{ type: 'GO_TO', step: 2 }], reviewState())
    const state = run(
      [
        { type: 'UPLOAD_STARTED' },
        (current) => ({ type: 'UPLOAD_FAILED', signature: currentUploadKey(current) as string }),
      ],
      base,
    )

    expect(state.uploading).toBe(false)
    expect(state.lastUpload).toMatchObject({ result: RESULT, retryFailed: true })
    expect(isUploadCurrent(state)).toBe(false)
    expect(state.reviewedRecipientsVersion).toBeNull()
    expect(canEnterStep(state, 3)).toBe(false)
    expect(run([{ type: 'GO_TO', step: 3 }], state).step).toBe(2)
  })

  it('validação bem-sucedida depois da falha libera a revisão de novo', () => {
    const base = run([{ type: 'GO_TO', step: 2 }], reviewState())
    const failed = run(
      [
        { type: 'UPLOAD_STARTED' },
        (current) => ({ type: 'UPLOAD_FAILED', signature: currentUploadKey(current) as string }),
      ],
      base,
    )

    const state = run([{ type: 'UPLOAD_STARTED' }, uploaded(), { type: 'GO_TO', step: 3 }], failed)

    expect(state.lastUpload?.retryFailed).toBeUndefined()
    expect(state.reviewedRecipientsVersion).toBe(RESULT.recipients_version)
    expect(state.step).toBe(3)
  })

  it('falha antes do upload (ex.: 409 no PATCH) não toca no relatório', () => {
    const base = run([{ type: 'GO_TO', step: 2 }], reviewState())

    const state = run([{ type: 'UPLOAD_STARTED' }, { type: 'UPLOAD_ABORTED' }], base)

    expect(state.uploading).toBe(false)
    expect(state.lastUpload).toEqual(base.lastUpload)
    expect(state.reviewedRecipientsVersion).toBe(RESULT.recipients_version)
    expect(canEnterStep(state, 3)).toBe(true)
  })

  it('falha sem relatório anterior só encerra o envio', () => {
    const base = run([SAVED, { type: 'SET_CSV', csv: csv() }, TEMPLATE, { type: 'GO_TO', step: 2 }])

    const state = run(
      [
        { type: 'UPLOAD_STARTED' },
        (current) => ({ type: 'UPLOAD_FAILED', signature: currentUploadKey(current) as string }),
      ],
      base,
    )

    expect(state.uploading).toBe(false)
    expect(state.lastUpload).toBeNull()
  })

  it('retomar um relatório com falha registrada não abre a revisão', () => {
    const { campaignId, details, mapping, schedule } = reviewState()
    const state = wizardReducer(initialWizardState(), {
      type: 'RESTORE',
      snapshot: {
        campaignId,
        creationKey: null,
        details,
        savedDetails: details,
        savedOutcomes: {},
        baseConfigVersion: 0,
        mapping,
        schedule,
        refusedSchedule: null,
        reviewedRecipientsVersion: RESULT.recipients_version,
        reviewedConfigVersion: null,
        lastUpload: { signature: null, result: RESULT, retryFailed: true },
      },
      campaign: server({ recipientsVersion: RESULT.recipients_version }),
    })

    expect(state.step).toBe(1)
    expect(canEnterStep(state, 3)).toBe(false)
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
    creationKey: null,
    details: DETAILS,
    savedDetails: DETAILS,
    savedOutcomes: {},
    baseConfigVersion: 0,
    mapping: initialWizardState().mapping,
    schedule: { mode: 'now' },
    refusedSchedule: null,
    reviewedRecipientsVersion: 1,
    reviewedConfigVersion: null,
  } as const

  it('com validação salva reabre na Tela 3, sem arquivo', () => {
    const state = run([
      {
        type: 'RESTORE',
        snapshot: { ...snapshot, lastUpload: { signature: null, result: RESULT } },
        campaign: server(),
      },
    ])
    expect(state).toMatchObject({ step: 3, campaignId: 7, csv: null })
  })

  it('sem validação reabre na Tela 1', () => {
    const state = run([{ type: 'RESTORE', snapshot: { ...snapshot, lastUpload: null }, campaign: server() }])
    expect(state).toMatchObject({ step: 1, campaignId: 7, csv: null })
  })

  it('RESET limpa tudo, inclusive o campaignId', () => {
    expect(wizardReducer(reviewState(), { type: 'RESET' })).toEqual(initialWizardState())
  })
})

describe('adoção da campanha criada (D38)', () => {
  const KEY = '3f2b8a6e-1c4d-4e7a-9b10-5d6e7f8a9b0c'
  const opening: Step[] = [
    { type: 'SET_DETAILS', details: DETAILS },
    { type: 'SET_CSV', csv: csv() },
    { type: 'CREATION_STARTED', key: KEY },
  ]
  const adopted = (campaign: ServerCampaign, details = DETAILS, conflict = false): WizardAction => ({
    type: 'CAMPAIGN_ADOPTED',
    campaign,
    details,
    conflict,
  })

  it('confirmação pura: a chave sai, a base vem do servidor e nada fica pendente', () => {
    const state = run([...opening, adopted(server({ configVersion: 0 }))])

    expect(state).toMatchObject({ campaignId: 7, creationKey: null, notice: null })
    expect(state.savedDetails).toEqual(DETAILS)
    expect(canEnterStep(state, 2)).toBe(true)
  })

  it('valores iguais escritos de outro jeito não contam como diferença', () => {
    const typed = { ...DETAILS, ratePerSecond: '1,50', budgetCapUsd: '10,00' }
    const stored = { ...DETAILS, ratePerSecond: '1.5', budgetCapUsd: '10' }

    const state = run([...opening, adopted(server({ details: stored }), typed)])

    expect(state.notice).toBeNull()
    expect(state.details).toEqual(typed)
    expect(canEnterStep(state, 2)).toBe(true)
  })

  it('servidor diferente: a tela não muda, nada é confirmado e o aviso diz o que difere', () => {
    const stored = { ...DETAILS, name: 'Original', budgetCapUsd: '5' }

    const state = run([...opening, adopted(server({ details: stored, configVersion: 3 }))])

    expect(state.details).toEqual(DETAILS)
    expect(state.savedDetails).toEqual(stored)
    expect(state.baseConfigVersion).toBe(3)
    expect(state.notice).toMatchObject({ action: 'none', title: 'Campanha original recuperada' })
    expect(state.notice?.hint).toContain('nome, teto de orçamento')
    expect(canEnterStep(state, 2)).toBe(false)
  })

  it('409 sempre avisa, mesmo sem nada a aplicar', () => {
    const state = run([...opening, adopted(server(), DETAILS, true)])

    expect(state.notice?.title).toBe('Campanha original recuperada')
  })

  it('desfechos do servidor não viram exclusão pendente', () => {
    const outcomes = { '0': 'interest' } as const

    const state = run([...opening, adopted(server({ outcomes }))])

    expect(state.mapping.outcomes).toEqual(outcomes)
    expect(pendingConfigChanges(state)).toEqual({})
  })

  it('fora de rascunho interrompe, sem deixar a chave para trás', () => {
    const state = run([...opening, adopted(server({ status: 'cancelled' }))])

    expect(isInterrupted(state)).toBe(true)
    expect(state.creationKey).toBeNull()
    expect(state.notice).toMatchObject({ action: 'stop', title: 'Campanha original recuperada' })
  })

  it('restoreCreation devolve o formulário sem campanha e sem arquivo', () => {
    const { campaignId, creationKey, details, savedDetails, savedOutcomes } = run(opening)
    const state = restoreCreation({
      ...initialWizardState(),
      campaignId,
      creationKey,
      details,
      savedDetails,
      savedOutcomes,
    })

    expect(state).toMatchObject({ step: 1, campaignId: null, creationKey: KEY, csv: null, details: DETAILS })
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

describe('servidor e aprovação humana', () => {
  it('a validação registra a versão da resposta do envio, e não a do GET', () => {
    const state = run([seen({ recipientsVersion: 9 })], reviewState())

    expect(state.reviewedRecipientsVersion).toBe(1)
    expect(recipientsReview(state)).toBe('changed')
  })

  it('a configuração só vale depois da confirmação', () => {
    const state = run([seen()], reviewState())

    expect(state.reviewedConfigVersion).toBeNull()
    expect(configReview(state)).toBe('unreviewed')
    expect(isReadyToStart(state)).toBe(false)
    expect(isReadyToStart(run([confirmed()], state))).toBe(true)
  })

  it('refetch não altera a versão revisada da lista', () => {
    const state = run([seen({ recipientsVersion: 5 }), seen({ recipientsVersion: 6 })], approvedState())

    expect(state.reviewedRecipientsVersion).toBe(1)
  })

  it('refetch não altera a versão revisada da configuração', () => {
    const state = run([seen({ configVersion: 4 }), seen({ configVersion: 5 })], approvedState())

    expect(state.reviewedConfigVersion).toBe(0)
  })

  it('refetch não altera savedDetails nem o que foi digitado', () => {
    const details = { ...DETAILS, budgetCapUsd: '50' }
    const state = run([seen({ configVersion: 4, details })], approvedState())

    expect(state.savedDetails).toEqual(DETAILS)
    expect(state.details).toEqual(DETAILS)
  })

  it('refetch igual ao aprovado mantém tudo liberado', () => {
    expect(isReadyToStart(run([seen(), seen()], approvedState()))).toBe(true)
  })

  it('GET mais antigo que o conhecido não desfaz a divergência', () => {
    const state = run([seen({ configVersion: 3 }), seen({ configVersion: 0 })], approvedState())

    expect(state.server?.configVersion).toBe(3)
  })

  it('GET de outra campanha é ignorado', () => {
    const state = run([seen({ id: 8, status: 'running' })], approvedState())

    expect(isInterrupted(state)).toBe(false)
    expect(state.server?.id).toBe(7)
  })
})

describe('mudança em outra aba', () => {
  it('lista: invalida o relatório, tira da Tela 3 e preserva o recuperável', () => {
    const before = approvedState()
    const state = run([seen({ recipientsVersion: 2 })], before)

    expect(state.step).toBe(2)
    expect(isUploadCurrent(state)).toBe(false)
    expect(canEnterStep(state, 3)).toBe(false)
    expect(isReadyToStart(state)).toBe(false)
    expect(state.lastUpload?.result).toEqual(RESULT)
    expect(state.mapping).toEqual(before.mapping)
    expect(state.csv).toBe(before.csv)
    expect(state.details).toEqual(before.details)
  })

  it('lista: o avanço não volta sozinho, só com nova validação', () => {
    const stale = run([seen({ recipientsVersion: 2 })], approvedState())
    expect(wizardReducer(stale, { type: 'GO_TO', step: 3 }).step).toBe(2)

    const state = run([uploaded({ ...RESULT, recipients_version: 2 })], stale)

    expect(state.reviewedRecipientsVersion).toBe(2)
    expect(canEnterStep(state, 3)).toBe(true)
  })

  it('configuração: fica na Tela 3, sem aprovação, até nova confirmação', () => {
    const details = { ...DETAILS, ratePerSecond: '9' }
    const changed = run([seen({ configVersion: 1, details })], approvedState())

    expect(changed.step).toBe(3)
    expect(configReview(changed)).toBe('changed')
    expect(hasConfigConflict(changed)).toBe(true)
    expect(isReadyToStart(changed)).toBe(false)

    const state = run([confirmed({ configVersion: 1, details })], changed)

    expect(state.reviewedConfigVersion).toBe(1)
    expect(state.savedDetails).toEqual(details)
    expect(state.details).toEqual(details)
    expect(isReadyToStart(run([seen({ configVersion: 1, details })], state))).toBe(true)
  })

  it('configuração de outra aba antes da primeira revisão também é conflito', () => {
    const state = run([seen({ configVersion: 1 })], reviewState())

    expect(hasConfigConflict(state)).toBe(true)
  })

  it('confirmar não vale para o que chegou depois da tela', () => {
    const state = run([confirmed({ configVersion: 1 }), seen({ configVersion: 2 })], reviewState())

    expect(configReview(state)).toBe('changed')
  })

  it('a confirmação traz os desfechos sem vencer o relatório', () => {
    const outcomes = { '0': 'interest' } as const
    const state = run([seen(), confirmed({ configVersion: 1, outcomes })], reviewState())

    expect(state.mapping.outcomes).toEqual(outcomes)
    expect(isUploadCurrent(state)).toBe(true)
    expect(state.step).toBe(3)
  })

  it('usar os valores atuais descarta a configuração digitada, fica com o nome e não aprova', () => {
    const typed = { ...DETAILS, name: 'Novo nome', budgetCapUsd: '30' }
    const remote = { ...DETAILS, ratePerSecond: '9', budgetCapUsd: '10' }
    const campaign = server({ configVersion: 1, details: remote })
    const state = run(
      [
        { type: 'GO_TO', step: 1 },
        { type: 'SET_DETAILS', details: typed },
        { type: 'SERVER_SEEN', campaign },
        { type: 'CONFIG_DISCARDED', campaign },
      ],
      approvedState(),
    )

    expect(state.details).toEqual({ ...remote, name: 'Novo nome' })
    expect(state.savedDetails).toEqual(remote)
    expect(state.reviewedConfigVersion).toBeNull()
    expect(hasConfigConflict(state)).toBe(false)
  })

  it('campanha fora de rascunho interrompe o assistente', () => {
    expect(isInterrupted(run([seen({ status: 'running' })], approvedState()))).toBe(true)
  })

  it('confirmar não vale para campanha fora de rascunho', () => {
    const state = run([confirmed({ status: 'running' })], reviewState())

    expect(state.reviewedConfigVersion).toBeNull()
  })
})

describe('alterações locais', () => {
  it.each([
    ['ritmo', { ratePerSecond: '3' }],
    ['janela', { windowStart: '08:00', windowEnd: '12:00' }],
    ['teto', { budgetCapUsd: '10' }],
  ])('mudar %s invalida a configuração revisada e preserva a lista', (_, change) => {
    const state = run([{ type: 'SET_DETAILS', details: { ...DETAILS, ...change } }], approvedState())

    expect(state.reviewedConfigVersion).toBeNull()
    expect(state.reviewedRecipientsVersion).toBe(1)
  })

  it('nome e descrição não fazem parte da configuração', () => {
    const details = { ...DETAILS, name: 'Outro', description: 'Nova' }
    const state = run([{ type: 'SET_DETAILS', details }], approvedState())

    expect(state.reviewedConfigVersion).toBe(0)
  })

  it('mesmo valor em outra escrita não invalida', () => {
    const start = run(
      [{ type: 'CAMPAIGN_SAVED', campaignId: 7, details: { ...DETAILS, ratePerSecond: '5' } }],
      approvedState(),
    )
    const reviewed = run(
      [
        confirmed({ configVersion: 1, details: { ...DETAILS, ratePerSecond: '5' } }),
        { type: 'SET_DETAILS', details: { ...DETAILS, ratePerSecond: '5,00' } },
      ],
      start,
    )

    expect(reviewed.reviewedConfigVersion).toBe(1)
  })

  it('PATCH bem-sucedido não aprova a configuração nova', () => {
    const details = { ...DETAILS, ratePerSecond: '3' }
    const state = run(
      [
        { type: 'CAMPAIGN_SAVED', campaignId: 7, details },
        seen({ configVersion: 1, details }),
      ],
      approvedState(),
    )

    expect(state.reviewedConfigVersion).toBeNull()
    expect(configReview(state)).toBe('unreviewed')
    expect(isReadyToStart(state)).toBe(false)
  })

  it('mudar o mapeamento invalida a lista revisada', () => {
    const state = run([{ type: 'UPDATE_MAPPING', mapping: { name: null } }], approvedState())

    expect(state.reviewedRecipientsVersion).toBeNull()
    expect(state.reviewedConfigVersion).toBe(0)
  })

  it('desfazer a mudança do mapeamento não devolve a aprovação', () => {
    const before = approvedState()
    const state = run(
      [
        { type: 'UPDATE_MAPPING', mapping: { name: null } },
        { type: 'UPDATE_MAPPING', mapping: before.mapping },
      ],
      before,
    )

    expect(state.reviewedRecipientsVersion).toBeNull()
    expect(canEnterStep(state, 3)).toBe(false)
  })

  it('trocar o arquivo invalida a lista revisada', () => {
    const state = run([{ type: 'SET_CSV', csv: csv() }], approvedState())

    expect(state.reviewedRecipientsVersion).toBeNull()
  })

  it('mudar o desfecho de um botão invalida a lista e a configuração', () => {
    const state = run([{ type: 'UPDATE_MAPPING', mapping: { outcomes: { '0': 'photos' } } }], approvedState())

    expect(state.reviewedRecipientsVersion).toBeNull()
    expect(state.reviewedConfigVersion).toBeNull()
  })

  it('resposta antiga de validação não registra versão', () => {
    const sent = run(
      [{ type: 'UPDATE_MAPPING', mapping: { name: null } }, { type: 'UPLOAD_STARTED' }],
      approvedState(),
    )
    const signature = currentUploadKey(sent) as string
    const state = run(
      [
        { type: 'UPDATE_MAPPING', mapping: { optIn: null } },
        { type: 'UPLOAD_DONE', result: { ...RESULT, recipients_version: 2 }, signature },
      ],
      sent,
    )

    expect(state.reviewedRecipientsVersion).toBeNull()
  })

  it('falha de envio mais novo retira a aprovação do relatório anterior', () => {
    const state = run(
      [
        { type: 'UPDATE_MAPPING', mapping: { name: null } },
        { type: 'UPLOAD_STARTED' },
        (current) => ({ type: 'UPLOAD_FAILED', signature: currentUploadKey(current) as string }),
      ],
      approvedState(),
    )

    expect(state.reviewedRecipientsVersion).toBeNull()
  })

  it('edição não cria outro id de campanha', () => {
    const details = { ...DETAILS, ratePerSecond: '3' }
    const state = run(
      [
        { type: 'SET_DETAILS', details },
        { type: 'CAMPAIGN_SAVED', campaignId: 7, details },
      ],
      approvedState(),
    )

    expect(state.campaignId).toBe(7)
  })
})

describe('restaurar compara com o servidor', () => {
  const persisted = {
    campaignId: 7,
    details: DETAILS,
    savedDetails: DETAILS,
    savedOutcomes: {},
    creationKey: null,
    baseConfigVersion: 0,
    mapping: initialWizardState().mapping,
    schedule: { mode: 'now' },
    refusedSchedule: null,
    lastUpload: { signature: null, result: RESULT },
    reviewedRecipientsVersion: 1,
    reviewedConfigVersion: 0,
  } as const

  const restored = (campaign: ServerCampaign) =>
    run([{ type: 'RESTORE', snapshot: persisted, campaign }])

  it('servidor igual: reabre a revisão com a aprovação guardada', () => {
    const state = restored(server())

    expect(state.step).toBe(3)
    expect(isReadyToStart(state)).toBe(true)
  })

  it('lista mais nova: não reabre a revisão e guarda a versão antiga', () => {
    const state = restored(server({ recipientsVersion: 2 }))

    expect(state.step).toBe(1)
    expect(state.reviewedRecipientsVersion).toBe(1)
    expect(recipientsReview(state)).toBe('changed')
    expect(canEnterStep(state, 3)).toBe(false)
  })

  it('configuração mais nova: reabre a revisão sem considerar aprovada', () => {
    const state = restored(server({ configVersion: 3 }))

    expect(state.step).toBe(3)
    expect(state.reviewedConfigVersion).toBe(0)
    expect(configReview(state)).toBe('changed')
    expect(isReadyToStart(state)).toBe(false)
  })

  it('versão guardada com relatório vencido explica a divergência e não abre a Tela 3', () => {
    const state = run([
      {
        type: 'RESTORE',
        snapshot: { ...persisted, lastUpload: { signature: STALE_UPLOAD, result: RESULT } },
        campaign: server({ recipientsVersion: 2 }),
      },
    ])

    expect(state.step).toBe(1)
    expect(recipientsReview(state)).toBe('changed')
    expect(canEnterStep(state, 3)).toBe(false)
  })

  it('relatório vencido com a mesma versão também não abre a Tela 3', () => {
    const state = run([
      {
        type: 'RESTORE',
        snapshot: { ...persisted, lastUpload: { signature: STALE_UPLOAD, result: RESULT } },
        campaign: server(),
      },
    ])

    expect(state.step).toBe(1)
  })

  it('relatório sem versão revisada não abre a Tela 3', () => {
    const state = run([
      {
        type: 'RESTORE',
        snapshot: { ...persisted, reviewedRecipientsVersion: null },
        campaign: server(),
      },
    ])

    expect(state.step).toBe(1)
  })
})

describe('recusas do backend', () => {
  const recovery = (action: Recovery['action']): WizardAction => ({
    type: 'RECOVER',
    recovery: { action, title: 'Título', message: 'Mensagem' },
  })

  it('revalidate volta à Tela 2, vence o relatório e mantém os dados', () => {
    const before = approvedState()
    const state = run([recovery('revalidate')], before)

    expect(state.step).toBe(2)
    expect(state.reviewedRecipientsVersion).toBeNull()
    expect(isUploadCurrent(state)).toBe(false)
    expect(state.mapping).toEqual(before.mapping)
    expect(state.notice?.title).toBe('Título')
    expect(canEnterStep(state, 3)).toBe(false)
  })

  it('review_config exige confirmar de novo, sem sair da revisão', () => {
    const state = run([recovery('review_config')], approvedState())

    expect(state.step).toBe(3)
    expect(state.reviewedConfigVersion).toBeNull()
    expect(state.reviewedRecipientsVersion).toBe(1)
  })

  it('budget volta à Tela 1 sem perder o relatório', () => {
    const state = run([recovery('budget')], approvedState())

    expect(state.step).toBe(1)
    expect(isUploadCurrent(state)).toBe(true)
  })

  it('schedule lembra o horário recusado mesmo depois de ele mudar', () => {
    const at = { mode: 'scheduled', localDateTime: '2030-07-01T09:00' } as const
    const refused = run(
      [{ type: 'SET_SCHEDULE', schedule: at }, recovery('schedule')],
      approvedState(),
    )
    expect(refused.refusedSchedule).toBe('2030-07-01T09:00')

    const changed = run(
      [{ type: 'SET_SCHEDULE', schedule: { ...at, localDateTime: '2030-07-01T09:05' } }],
      refused,
    )
    expect(changed.scheduleError).toBeNull()
    expect(changed.refusedSchedule).toBe('2030-07-01T09:00')
  })

  it('schedule guarda o erro até o horário mudar', () => {
    const state = run([recovery('schedule')], approvedState())

    expect(state.scheduleError).toBe('Mensagem')
    expect(state.step).toBe(3)
    expect(run([{ type: 'SET_SCHEDULE', schedule: { mode: 'now' } }], state).scheduleError).toBeNull()
  })

  it('stop interrompe', () => {
    expect(isInterrupted(run([recovery('stop')], approvedState()))).toBe(true)
  })

  it('verify_start bloqueia até conferir', () => {
    const state = run([recovery('verify_start')], approvedState())
    expect(state.startGuard).toBe('verifying')
    expect(isReadyToStart(state)).toBe(false)

    expect(isReadyToStart(run([{ type: 'START_CHECKED', draft: false }], state))).toBe(false)
    expect(isReadyToStart(run([{ type: 'START_CHECKED', draft: true }], state))).toBe(true)
  })

  it('validar de novo apaga o aviso', () => {
    const state = run([recovery('revalidate'), uploaded()], approvedState())

    expect(state.notice).toBeNull()
  })
})

describe('versão-base da configuração', () => {
  const OPT_OUT = { '0': 'interest', '1': 'opt_out' } as const
  const newer = (outcomes: ServerCampaign['outcomes'] = OPT_OUT) =>
    server({ configVersion: 1, outcomes })

  it('o POST define a base; refetch nunca a move, nem com configuração mais nova', () => {
    const state = run([seen({ configVersion: 4, outcomes: OPT_OUT })], reviewState())

    expect(state.baseConfigVersion).toBe(0)
    expect(state.savedOutcomes).toEqual({})
    expect(state.mapping.outcomes).toEqual({})
    expect(hasConfigConflict(state)).toBe(true)
  })

  it('GET atrasado, com versão menor que a base, não é conflito', () => {
    const state = run([{ type: 'OUTCOMES_SAVED', campaign: newer() }, seen()], reviewState())

    expect(state.baseConfigVersion).toBe(1)
    expect(hasConfigConflict(state)).toBe(false)
  })

  it('sem base (rascunho antigo) qualquer servidor é conflito', () => {
    const state = run([seen()], { ...reviewState(), baseConfigVersion: null })

    expect(hasConfigConflict(state)).toBe(true)
  })

  it('PATCH só de nome não move a base: a resposta pode trazer a versão de outra aba', () => {
    const state = run(
      [{ type: 'CAMPAIGN_SAVED', campaignId: 7, details: { ...DETAILS, name: 'Outro' } }],
      reviewState(),
    )

    expect(state.baseConfigVersion).toBe(0)
  })

  it('PATCH protegido move a base para a versão gravada', () => {
    const state = run(
      [{ type: 'CAMPAIGN_SAVED', ...SAVED, config: { configVersion: 3, outcomes: OPT_OUT } }],
      reviewState(),
    )

    expect(state).toMatchObject({ baseConfigVersion: 3, savedOutcomes: OPT_OUT })
  })

  it('o que há para gravar ignora a ordem das chaves e nome e descrição', () => {
    const state = run(
      [
        { type: 'OUTCOMES_SAVED', campaign: { configVersion: 0, outcomes: { '0': 'interest', '1': 'other' } } },
        { type: 'UPDATE_MAPPING', mapping: { outcomes: { '1': 'other', '0': 'interest' } } },
        { type: 'GO_TO', step: 1 },
        { type: 'SET_DETAILS', details: { ...DETAILS, name: 'Outro' } },
      ],
      reviewState(),
    )

    expect(pendingConfigChanges(state)).toEqual({})
    expect(hasPendingConfig(state)).toBe(false)
  })

  it('alterar um desfecho vira intenção de gravar e invalida a confirmação anterior', () => {
    const state = run([{ type: 'UPDATE_MAPPING', mapping: { outcomes: OPT_OUT } }], approvedState())

    expect(pendingConfigChanges(state)).toEqual({ button_outcomes: OPT_OUT })
    expect(state.reviewedConfigVersion).toBeNull()
  })

  it('valor limpo na Tela 1 é intenção de gravar null', () => {
    const state = run(
      [
        { type: 'CAMPAIGN_SAVED', campaignId: 7, details: { ...DETAILS, budgetCapUsd: '10' } },
        { type: 'GO_TO', step: 1 },
        { type: 'SET_DETAILS', details: { ...DETAILS, budgetCapUsd: '' } },
      ],
      reviewState(),
    )

    expect(pendingConfigChanges(state)).toEqual({ budget_cap_usd: null })
  })

  it('usar os valores atuais troca a base e os desfechos, sem aprovar', () => {
    const campaign = newer()
    const state = run(
      [
        { type: 'UPDATE_MAPPING', mapping: { outcomes: { '0': 'rejection' } } },
        { type: 'SERVER_SEEN', campaign },
        { type: 'CONFIG_DISCARDED', campaign },
      ],
      approvedState(),
    )

    expect(state).toMatchObject({
      baseConfigVersion: 1,
      savedOutcomes: OPT_OUT,
      reviewedConfigVersion: null,
    })
    expect(state.mapping.outcomes).toEqual(OPT_OUT)
    expect(hasPendingConfig(state)).toBe(false)
    expect(hasConfigConflict(state)).toBe(false)
  })

  it('manter grava sobre a versão vista e nunca vale como revisão', () => {
    const mine = { '0': 'rejection' } as const
    const kept = server({ configVersion: 2, outcomes: mine })
    const state = run(
      [
        { type: 'UPDATE_MAPPING', mapping: { outcomes: mine } },
        { type: 'SERVER_SEEN', campaign: newer() },
        { type: 'CONFIG_KEPT', campaign: kept },
      ],
      approvedState(),
    )

    expect(state).toMatchObject({ baseConfigVersion: 2, savedOutcomes: mine, reviewedConfigVersion: null })
    expect(state.mapping.outcomes).toEqual(mine)
    expect(isReadyToStart(state)).toBe(false)
  })

  it('valor normalizado pela API não deixa sobra local depois de manter', () => {
    const kept = server({ configVersion: 2, details: { ...DETAILS, ratePerSecond: '3.5' } })
    const state = run(
      [
        { type: 'GO_TO', step: 1 },
        { type: 'SET_DETAILS', details: { ...DETAILS, ratePerSecond: '3,50' } },
        { type: 'CONFIG_KEPT', campaign: kept },
      ],
      approvedState(),
    )

    expect(hasUnsavedDetails(state)).toBe(false)
  })

  it('nome trocado em outra aba não prende a Tela 2 depois de usar os valores atuais', () => {
    const remote = { ...DETAILS, name: 'Nome da outra aba' }
    const campaign = server({ configVersion: 1, details: remote })
    const state = run([{ type: 'CONFIG_DISCARDED', campaign }], reviewState())

    expect(state.details.name).toBe('Nome da outra aba')
    expect(hasUnsavedDetails(state)).toBe(false)
  })

  it('decisão sobre outra campanha é ignorada', () => {
    const before = reviewState()
    const other = server({ id: 8, configVersion: 9 })

    expect(run([{ type: 'CONFIG_DISCARDED', campaign: other }], before)).toBe(before)
    expect(run([{ type: 'CONFIG_KEPT', campaign: other }], before)).toBe(before)
  })

  it('duas sessões independentes: cada conflito exige uma decisão com a versão daquele momento', () => {
    const rule = (version: number, stored: number) => version === stored
    let stored = 0
    let a = reviewState()
    let b = reviewState()
    const saved = (configVersion: number, outcomes: ServerCampaign['outcomes']) =>
      server({ configVersion, outcomes })

    a = run([{ type: 'UPDATE_MAPPING', mapping: { outcomes: { '0': 'interest' } } }], a)
    b = run([{ type: 'UPDATE_MAPPING', mapping: { outcomes: { '0': 'opt_out' } } }], b)

    expect(rule(a.baseConfigVersion as number, stored)).toBe(true)
    stored = 1
    a = run([{ type: 'OUTCOMES_SAVED', campaign: saved(1, { '0': 'interest' }) }], a)

    expect(rule(b.baseConfigVersion as number, stored)).toBe(false)
    b = run([{ type: 'SERVER_SEEN', campaign: saved(1, { '0': 'interest' }) }], b)
    expect(hasConfigConflict(b)).toBe(true)
    expect(b.mapping.outcomes).toEqual({ '0': 'opt_out' })

    stored = 2
    a = run([{ type: 'OUTCOMES_SAVED', campaign: saved(2, { '0': 'other' }) }], a)
    expect(rule((b.server as ServerCampaign).configVersion, stored)).toBe(false)
    b = run([{ type: 'SERVER_SEEN', campaign: saved(2, { '0': 'other' }) }], b)
    expect(hasConfigConflict(b)).toBe(true)

    expect(rule((b.server as ServerCampaign).configVersion, stored)).toBe(true)
    b = run([{ type: 'CONFIG_KEPT', campaign: saved(3, { '0': 'opt_out' }) }], b)
    expect(b).toMatchObject({ baseConfigVersion: 3, reviewedConfigVersion: null })
    expect(hasConfigConflict(b)).toBe(false)
    expect(hasConfigConflict(run([seen({ configVersion: 3 })], a))).toBe(true)
  })
})
