import type {
  CampaignPatchBody,
  CampaignStatus,
  OutcomeType,
  UploadResult,
} from '@/api/campaigns'
import type { CsvContents } from '@/lib/csv'

import {
  configDiffers,
  configPatch,
  differingDetails,
  outcomesDiffer,
  rebaseDetails,
} from './campaignDetails'
import {
  emptyMappingDraft,
  reconcileMapping,
  type RecipientMappingDraft,
  uploadSignature,
} from './recipientMapping'
import {
  NOT_STARTED,
  type Recovery,
  recoveredCampaign,
  recoveredOutsideDraft,
  START_UNVERIFIED,
} from './wizardRecovery'

export type WizardStep = 1 | 2 | 3

/** Valores do formulário da Tela 1, como texto. */
export interface CampaignDetails {
  name: string
  description: string
  ratePerSecond: string
  windowStart: string
  windowEnd: string
  budgetCapUsd: string
}

export type WizardCsv = CsvContents & { file: File }

/** Assinatura que nunca coincide com a chave de um envio: o relatório não vale mais. */
export const STALE_UPLOAD = 'desatualizado'

export interface LastUpload {
  /** null depois de retomar um relatório válido: o arquivo não volta, então não há o que comparar. */
  signature: string | null
  result: UploadResult
  /**
   * Uma validação posterior a este relatório falhou. Ele fica só para consulta: não libera a revisão, nem
   * para o mesmo arquivo e mapeamento, até outra validação terminar com sucesso (UX-01A.2).
   */
  retryFailed?: boolean
}

export type Schedule = { mode: 'now' } | { mode: 'scheduled'; localDateTime: string }

/** O último GET da campanha: o que existe no servidor, que não é o que alguém aprovou. */
export interface ServerCampaign {
  id: number
  status: CampaignStatus
  recipientsVersion: number
  configVersion: number
  details: CampaignDetails
  outcomes: Record<string, OutcomeType>
}

export type ReviewStatus = 'checking' | 'unreviewed' | 'current' | 'changed'

/** Depois de uma falha ambígua no start, nova tentativa só com o estado conferido. */
export type StartGuard = 'ready' | 'verifying' | 'unverified'

export interface WizardState {
  step: WizardStep
  campaignId: number | null
  /** Idempotency-Key da criação em aberto. Nasce antes do primeiro POST e só sai ao adotar a campanha (D38). */
  creationKey: string | null
  details: CampaignDetails
  /** O que a API já tem; a diferença para `details` é o que vai no PATCH. */
  savedDetails: CampaignDetails | null
  /** Idem para os desfechos: sem diferença para `mapping.outcomes`, não há o que gravar. */
  savedOutcomes: Record<string, OutcomeType> | null
  /**
   * config_version sobre a qual `savedDetails` e `savedOutcomes` foram lidos: vai em todo PATCH protegido.
   * Não é aprovação, e refetch não escreve aqui: só uma gravação própria ou a decisão de usar o servidor.
   */
  baseConfigVersion: number | null
  csv: WizardCsv | null
  /** Sobe a cada seleção: dois arquivos com os mesmos metadados continuam sendo dois. */
  csvRevision: number
  mapping: RecipientMappingDraft
  lastUpload: LastUpload | null
  /** Vive aqui, e não na tela, porque a resposta pode chegar depois de sair da Tela 2. */
  uploading: boolean
  schedule: Schedule
  /** recipients_version do relatório que o usuário viu. Só uma validação escreve aqui (D27). */
  reviewedRecipientsVersion: number | null
  /** config_version dos valores que o usuário confirmou. Só a confirmação escreve aqui (D28). */
  reviewedConfigVersion: number | null
  server: ServerCampaign | null
  notice: Recovery | null
  scheduleError: string | null
  /** Último horário que a API deu por vencido: o relógio dela vale mais que o desta máquina. */
  refusedSchedule: string | null
  startGuard: StartGuard
  /** A API recusou por a campanha não ser mais rascunho. */
  interrupted: boolean
}

/** O que volta do sessionStorage. Sem arquivo: o CSV não é guardado. O servidor é sempre lido de novo. */
export type WizardSnapshot = Pick<
  WizardState,
  | 'campaignId'
  | 'creationKey'
  | 'details'
  | 'savedDetails'
  | 'savedOutcomes'
  | 'baseConfigVersion'
  | 'mapping'
  | 'lastUpload'
  | 'schedule'
  | 'refusedSchedule'
  | 'reviewedRecipientsVersion'
  | 'reviewedConfigVersion'
>

export type WizardAction =
  | { type: 'SET_DETAILS'; details: CampaignDetails }
  | {
      type: 'CAMPAIGN_SAVED'
      campaignId: number
      details: CampaignDetails
      /** Só quando a configuração foi gravada: PATCH de nome não diz nada sobre ela. */
      config?: Pick<ServerCampaign, 'configVersion' | 'outcomes'>
    }
  | { type: 'CREATION_STARTED'; key: string }
  | {
      type: 'CAMPAIGN_ADOPTED'
      campaign: ServerCampaign
      details: CampaignDetails
      /** O POST foi recusado por trazer outro payload: o usuário precisa saber que a campanha é a original. */
      conflict: boolean
    }
  | { type: 'OUTCOMES_SAVED'; campaign: Pick<ServerCampaign, 'configVersion' | 'outcomes'> }
  | { type: 'SET_CSV'; csv: WizardCsv }
  | { type: 'UPDATE_MAPPING'; mapping: Partial<RecipientMappingDraft> }
  | { type: 'UPLOAD_STARTED' }
  | { type: 'UPLOAD_DONE'; result: UploadResult; signature: string }
  | { type: 'UPLOAD_FAILED'; signature: string }
  /** A validação parou antes do upload (ex.: 409 no PATCH dos desfechos): a lista não foi tocada. */
  | { type: 'UPLOAD_ABORTED' }
  | { type: 'GO_TO'; step: WizardStep }
  | { type: 'SET_SCHEDULE'; schedule: Schedule }
  | { type: 'SERVER_SEEN'; campaign: ServerCampaign }
  | { type: 'CONFIG_DISCARDED'; campaign: ServerCampaign }
  | { type: 'CONFIG_KEPT'; campaign: ServerCampaign }
  | { type: 'CONFIG_REVIEWED'; campaign: ServerCampaign }
  | { type: 'RECOVER'; recovery: Recovery }
  | { type: 'START_CHECKED'; draft: boolean }
  | { type: 'RESTORE'; snapshot: WizardSnapshot; campaign: ServerCampaign }
  | { type: 'RESET' }

const EMPTY_DETAILS: CampaignDetails = {
  name: '',
  description: '',
  ratePerSecond: '',
  windowStart: '',
  windowEnd: '',
  budgetCapUsd: '',
}

export function initialWizardState(): WizardState {
  return {
    step: 1,
    campaignId: null,
    creationKey: null,
    details: EMPTY_DETAILS,
    savedDetails: null,
    savedOutcomes: null,
    baseConfigVersion: null,
    csv: null,
    csvRevision: 0,
    mapping: emptyMappingDraft(),
    lastUpload: null,
    uploading: false,
    schedule: { mode: 'now' },
    reviewedRecipientsVersion: null,
    reviewedConfigVersion: null,
    server: null,
    notice: null,
    scheduleError: null,
    refusedSchedule: null,
    startGuard: 'ready',
    interrupted: false,
  }
}

/** Depois do F5, sem campanha conhecida: o formulário volta e nada é chamado até o próximo clique. */
export function restoreCreation(snapshot: WizardSnapshot): WizardState {
  return { ...initialWizardState(), ...snapshot }
}

function compareReview(reviewed: number | null, server: number | undefined): ReviewStatus {
  if (server === undefined) return 'checking'
  if (reviewed === null) return 'unreviewed'
  return reviewed === server ? 'current' : 'changed'
}

export function recipientsReview(state: WizardState): ReviewStatus {
  return compareReview(state.reviewedRecipientsVersion, state.server?.recipientsVersion)
}

export function configReview(state: WizardState): ReviewStatus {
  return compareReview(state.reviewedConfigVersion, state.server?.configVersion)
}

/** O servidor passou da versão-base: gravar agora seria decidir sem ter visto. Menor é só GET atrasado. */
export function hasConfigConflict({ server, baseConfigVersion }: WizardState): boolean {
  return server !== null && (baseConfigVersion === null || server.configVersion > baseConfigVersion)
}

/** O que o usuário quer gravar na configuração: a Tela 1 e os desfechos dos botões. */
export function pendingConfigChanges(state: WizardState): CampaignPatchBody {
  const { details, savedDetails, savedOutcomes, server, mapping } = state
  const base = savedOutcomes ?? server?.outcomes ?? {}
  return {
    ...(savedDetails ? configPatch(savedDetails, details) : {}),
    ...(outcomesDiffer(base, mapping.outcomes) ? { button_outcomes: mapping.outcomes } : {}),
  }
}

export function hasPendingConfig(state: WizardState): boolean {
  return Object.keys(pendingConfigChanges(state)).length > 0
}

export function isInterrupted({ interrupted, server }: WizardState): boolean {
  return interrupted || (server !== null && server.status !== 'draft')
}

/** Identifica exatamente o que iria para a API agora: campanha, seleção do arquivo e mapeamento. */
export function currentUploadKey(state: WizardState): string | null {
  const { campaignId, csv, csvRevision, mapping } = state
  if (campaignId === null || !csv) return null
  return JSON.stringify([campaignId, csvRevision, uploadSignature(csv.file, mapping)])
}

/** O relatório na tela corresponde ao arquivo e ao mapeamento atuais? */
export function isUploadCurrent(state: WizardState): boolean {
  const { lastUpload, csv } = state
  if (!lastUpload || lastUpload.retryFailed || recipientsReview(state) === 'changed') return false
  if (!csv) return lastUpload.signature === null
  return lastUpload.signature === currentUploadKey(state)
}

/** Mudou algo na Tela 1 que a API ainda não tem? Sair pelo stepper perderia o PATCH do Continuar. */
export function hasUnsavedDetails({ details, savedDetails }: WizardState): boolean {
  return savedDetails !== null && JSON.stringify(details) !== JSON.stringify(savedDetails)
}

/** Pré-condições para avançar. Quem decide de verdade o que pode sair é o backend. */
export function canEnterStep(state: WizardState, step: WizardStep): boolean {
  if (step === 1) return true
  if (step === 2) {
    return state.campaignId !== null && state.csv !== null && !hasUnsavedDetails(state)
  }
  return (
    state.campaignId !== null &&
    !hasUnsavedDetails(state) &&
    !state.uploading &&
    state.reviewedRecipientsVersion !== null &&
    isUploadCurrent(state) &&
    (state.lastUpload?.result.valid ?? 0) > 0
  )
}

/** A condição do disparo: lista e configuração revisadas são as que o servidor tem agora. */
export function isReadyToStart(state: WizardState): boolean {
  return (
    state.step === 3 &&
    canEnterStep(state, 3) &&
    !isInterrupted(state) &&
    recipientsReview(state) === 'current' &&
    configReview(state) === 'current' &&
    !hasConfigConflict(state) &&
    state.startGuard === 'ready'
  )
}

/** Uma alteração local não some ao ser desfeita: o que estiver fora do relatório exige validar. */
function keepRecipientsReview(next: WizardState): WizardState {
  return isUploadCurrent(next) ? next : { ...next, reviewedRecipientsVersion: null }
}

function keepConfigReview(state: WizardState, next: WizardState): WizardState {
  const changed =
    (state.savedDetails !== null && configDiffers(state.savedDetails, next.details)) ||
    JSON.stringify(state.mapping.outcomes) !== JSON.stringify(next.mapping.outcomes)
  return changed ? { ...next, reviewedConfigVersion: null } : next
}

/** Passa a valer o que o servidor tem. O relatório visto continua valendo: desfecho não muda a lista. */
function withServerBase(state: WizardState, campaign: ServerCampaign): WizardState {
  const next: WizardState = {
    ...state,
    details: rebaseDetails(state.savedDetails ?? campaign.details, state.details, campaign.details),
    savedDetails: campaign.details,
    savedOutcomes: campaign.outcomes,
    baseConfigVersion: campaign.configVersion,
    mapping: { ...state.mapping, outcomes: campaign.outcomes },
    notice: null,
  }
  return state.lastUpload && isUploadCurrent(state)
    ? { ...next, lastUpload: { ...state.lastUpload, signature: currentUploadKey(next) } }
    : next
}

/**
 * A criação deixa de ser uma intenção: passa a existir uma campanha, e tudo que a base guarda vem dela. Quando
 * o que está na tela coincide com o servidor, é a confirmação de sempre. Quando não, a tela continua com o que
 * o usuário digitou, sem gravar: quem aplica é o próximo Continuar, pelo PATCH protegido pela versão.
 */
function adoptCampaign(
  state: WizardState,
  campaign: ServerCampaign,
  details: CampaignDetails,
  conflict: boolean,
): WizardState {
  const differing = differingDetails(campaign.details, details)
  const adopted: WizardState = {
    ...state,
    campaignId: campaign.id,
    creationKey: null,
    details,
    savedDetails: differing.length > 0 ? campaign.details : details,
    savedOutcomes: campaign.outcomes,
    baseConfigVersion: campaign.configVersion,
    mapping: { ...state.mapping, outcomes: campaign.outcomes },
    server: campaign,
    notice: null,
  }
  if (campaign.status !== 'draft') return recover(adopted, recoveredOutsideDraft(campaign.id))
  return conflict || differing.length > 0
    ? { ...adopted, notice: recoveredCampaign(campaign, differing) }
    : adopted
}

function recover(state: WizardState, recovery: Recovery): WizardState {
  const next = { ...state, notice: recovery }
  switch (recovery.action) {
    case 'revalidate':
      return {
        ...next,
        step: 2,
        reviewedRecipientsVersion: null,
        lastUpload: state.lastUpload && { ...state.lastUpload, signature: STALE_UPLOAD },
      }
    case 'review_config':
      return { ...next, reviewedConfigVersion: null }
    case 'budget':
      return { ...next, step: 1 }
    case 'schedule':
      return {
        ...state,
        scheduleError: recovery.message,
        refusedSchedule:
          state.schedule.mode === 'scheduled' ? state.schedule.localDateTime : state.refusedSchedule,
      }
    case 'stop':
      return { ...next, interrupted: true }
    case 'verify_start':
      return { ...next, startGuard: 'verifying' }
    case 'none':
      return next
  }
}

export function wizardReducer(state: WizardState, action: WizardAction): WizardState {
  switch (action.type) {
    case 'SET_DETAILS':
      return keepConfigReview(state, { ...state, details: action.details })
    case 'CAMPAIGN_SAVED':
      // O PATCH bem-sucedido grava, mas não aprova: a nova versão continua sem revisão.
      return keepConfigReview(state, {
        ...state,
        campaignId: action.campaignId,
        details: action.details,
        savedDetails: action.details,
        notice: null,
        ...(action.config && {
          baseConfigVersion: action.config.configVersion,
          savedOutcomes: action.config.outcomes,
        }),
      })
    case 'CREATION_STARTED':
      return { ...state, creationKey: action.key }
    case 'CAMPAIGN_ADOPTED':
      return adoptCampaign(state, action.campaign, action.details, action.conflict)
    case 'OUTCOMES_SAVED':
      return {
        ...state,
        baseConfigVersion: action.campaign.configVersion,
        savedOutcomes: action.campaign.outcomes,
      }
    case 'SET_CSV':
      return keepRecipientsReview({
        ...state,
        csv: action.csv,
        csvRevision: state.csvRevision + 1,
        mapping: reconcileMapping(state.mapping, action.csv.headers),
      })
    case 'UPDATE_MAPPING': {
      const next = { ...state, mapping: { ...state.mapping, ...action.mapping } }
      return keepRecipientsReview(keepConfigReview(state, next))
    }
    case 'UPLOAD_STARTED':
      return { ...state, uploading: true }
    case 'UPLOAD_DONE':
      // A assinatura é a do envio: o que mudou enquanto a resposta vinha não foi validado. A resposta
      // antiga não é descartada: ela diz o que a API gravou e deixa claro que falta validar de novo.
      return {
        ...state,
        uploading: false,
        lastUpload: { signature: action.signature, result: action.result },
        reviewedRecipientsVersion:
          action.signature === currentUploadKey(state) ? action.result.recipients_version : null,
        // O GET que acompanha o upload pode ter falhado: esta resposta já diz a versão da lista.
        server: state.server && {
          ...state.server,
          recipientsVersion: Math.max(state.server.recipientsVersion, action.result.recipients_version),
        },
        notice: null,
      }
    case 'UPLOAD_FAILED':
      // O upload saiu e falhou: pode ter gravado antes de falhar, e a pessoa não sabe o que valeu. O relatório
      // anterior fica só para consulta, mesmo com o mesmo arquivo e mapeamento, até validar com sucesso.
      return {
        ...state,
        uploading: false,
        ...(state.lastUpload
          ? {
              lastUpload: { ...state.lastUpload, signature: STALE_UPLOAD, retryFailed: true },
              reviewedRecipientsVersion: null,
            }
          : {}),
      }
    case 'UPLOAD_ABORTED':
      // Nada chegou à lista: o relatório continua valendo. O conflito segue o próprio contrato.
      return { ...state, uploading: false }
    case 'GO_TO':
      // Voltar é sempre livre; só avançar tem pré-condição.
      return action.step < state.step || canEnterStep(state, action.step)
        ? { ...state, step: action.step }
        : state
    case 'SET_SCHEDULE':
      return { ...state, schedule: action.schedule, scheduleError: null }
    case 'SERVER_SEEN': {
      const { campaign } = action
      const known = state.server
      // As versões só sobem: um GET menor é anterior ao que já se sabe.
      const outdated =
        known !== null &&
        (campaign.recipientsVersion < known.recipientsVersion ||
          campaign.configVersion < known.configVersion)
      if (campaign.id !== state.campaignId || outdated) return state
      const next = { ...state, server: campaign }
      return next.step === 3 && !canEnterStep(next, 3) ? { ...next, step: 2 } : next
    }
    case 'CONFIG_DISCARDED': {
      const { campaign } = action
      return campaign.id === state.campaignId ? withServerBase(state, campaign) : state
    }
    case 'CONFIG_KEPT': {
      const { campaign } = action
      if (campaign.id !== state.campaignId) return state
      return { ...withServerBase(state, campaign), reviewedConfigVersion: null }
    }
    case 'CONFIG_REVIEWED': {
      const { campaign } = action
      if (campaign.id !== state.campaignId || campaign.status !== 'draft') return state
      return { ...withServerBase(state, campaign), reviewedConfigVersion: campaign.configVersion }
    }
    case 'RECOVER':
      return recover(state, action.recovery)
    case 'START_CHECKED':
      return {
        ...state,
        startGuard: action.draft ? 'ready' : 'unverified',
        notice: action.draft ? NOT_STARTED : START_UNVERIFIED,
      }
    case 'RESTORE': {
      const restored: WizardState = {
        ...state,
        ...action.snapshot,
        server: action.campaign,
        csv: null,
        step: 1,
      }
      return { ...restored, step: canEnterStep(restored, 3) ? 3 : 1 }
    }
    case 'RESET':
      return initialWizardState()
  }
}
