import type { UploadResult } from '@/api/campaigns'
import type { CsvContents } from '@/lib/csv'

import {
  emptyMappingDraft,
  reconcileMapping,
  type RecipientMappingDraft,
  uploadSignature,
} from './recipientMapping'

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
}

export type Schedule = { mode: 'now' } | { mode: 'scheduled'; localDateTime: string }

export interface WizardState {
  step: WizardStep
  campaignId: number | null
  details: CampaignDetails
  /** O que a API já tem; a diferença para `details` é o que vai no PATCH. */
  savedDetails: CampaignDetails | null
  csv: WizardCsv | null
  /** Sobe a cada seleção: dois arquivos com os mesmos metadados continuam sendo dois. */
  csvRevision: number
  mapping: RecipientMappingDraft
  lastUpload: LastUpload | null
  /** Vive aqui, e não na tela, porque a resposta pode chegar depois de sair da Tela 2. */
  uploading: boolean
  schedule: Schedule
}

/** O que volta do sessionStorage. Sem arquivo: o CSV não é guardado. */
export type WizardSnapshot = Omit<WizardState, 'step' | 'csv' | 'csvRevision' | 'uploading'>

export type WizardAction =
  | { type: 'SET_DETAILS'; details: CampaignDetails }
  | { type: 'CAMPAIGN_SAVED'; campaignId: number; details: CampaignDetails }
  | { type: 'SET_CSV'; csv: WizardCsv }
  | { type: 'UPDATE_MAPPING'; mapping: Partial<RecipientMappingDraft> }
  | { type: 'UPLOAD_STARTED' }
  | { type: 'UPLOAD_DONE'; result: UploadResult; signature: string }
  | { type: 'UPLOAD_FAILED'; signature: string }
  | { type: 'GO_TO'; step: WizardStep }
  | { type: 'SET_SCHEDULE'; schedule: Schedule }
  | { type: 'RESTORE'; snapshot: WizardSnapshot }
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
    details: EMPTY_DETAILS,
    savedDetails: null,
    csv: null,
    csvRevision: 0,
    mapping: emptyMappingDraft(),
    lastUpload: null,
    uploading: false,
    schedule: { mode: 'now' },
  }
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
  if (!lastUpload) return false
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
    isUploadCurrent(state) &&
    (state.lastUpload?.result.valid ?? 0) > 0
  )
}

export function wizardReducer(state: WizardState, action: WizardAction): WizardState {
  switch (action.type) {
    case 'SET_DETAILS':
      return { ...state, details: action.details }
    case 'CAMPAIGN_SAVED':
      return {
        ...state,
        campaignId: action.campaignId,
        details: action.details,
        savedDetails: action.details,
      }
    case 'SET_CSV':
      return {
        ...state,
        csv: action.csv,
        csvRevision: state.csvRevision + 1,
        mapping: reconcileMapping(state.mapping, action.csv.headers),
      }
    case 'UPDATE_MAPPING':
      return { ...state, mapping: { ...state.mapping, ...action.mapping } }
    case 'UPLOAD_STARTED':
      return { ...state, uploading: true }
    case 'UPLOAD_DONE':
      // A assinatura é a do envio: o que mudou enquanto a resposta vinha não foi validado. A resposta
      // antiga não é descartada: ela diz o que a API gravou e deixa claro que falta validar de novo.
      return {
        ...state,
        uploading: false,
        lastUpload: { signature: action.signature, result: action.result },
      }
    case 'UPLOAD_FAILED':
      // A falha pode ter vindo depois de gravar: outro envio pode ter trocado a lista do relatório.
      return {
        ...state,
        uploading: false,
        lastUpload:
          state.lastUpload && state.lastUpload.signature !== action.signature
            ? { ...state.lastUpload, signature: STALE_UPLOAD }
            : state.lastUpload,
      }
    case 'GO_TO':
      // Voltar é sempre livre; só avançar tem pré-condição.
      return action.step < state.step || canEnterStep(state, action.step)
        ? { ...state, step: action.step }
        : state
    case 'SET_SCHEDULE':
      return { ...state, schedule: action.schedule }
    case 'RESTORE': {
      const restored: WizardState = { ...state, ...action.snapshot, csv: null, step: 1 }
      return { ...restored, step: canEnterStep(restored, 3) ? 3 : 1 }
    }
    case 'RESET':
      return initialWizardState()
  }
}
