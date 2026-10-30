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

export interface LastUpload {
  /** null depois de recarregar a página: o arquivo não volta, então não há o que comparar. */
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
  mapping: RecipientMappingDraft
  lastUpload: LastUpload | null
  schedule: Schedule
}

/** O que volta do sessionStorage. Sem arquivo: o CSV não é guardado. */
export type WizardSnapshot = Omit<WizardState, 'step' | 'csv'>

export type WizardAction =
  | { type: 'SET_DETAILS'; details: CampaignDetails }
  | { type: 'CAMPAIGN_SAVED'; campaignId: number; details: CampaignDetails }
  | { type: 'SET_CSV'; csv: WizardCsv }
  | { type: 'UPDATE_MAPPING'; mapping: Partial<RecipientMappingDraft> }
  | { type: 'UPLOAD_DONE'; result: UploadResult }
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
    mapping: emptyMappingDraft(),
    lastUpload: null,
    schedule: { mode: 'now' },
  }
}

/** O relatório na tela corresponde ao arquivo e ao mapeamento atuais? */
export function isUploadCurrent({ lastUpload, csv, mapping }: WizardState): boolean {
  if (!lastUpload) return false
  if (!csv) return lastUpload.signature === null
  return lastUpload.signature === uploadSignature(csv.file, mapping)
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
        mapping: reconcileMapping(state.mapping, action.csv.headers),
      }
    case 'UPDATE_MAPPING':
      return { ...state, mapping: { ...state.mapping, ...action.mapping } }
    case 'UPLOAD_DONE':
      return {
        ...state,
        lastUpload: {
          signature: state.csv ? uploadSignature(state.csv.file, state.mapping) : null,
          result: action.result,
        },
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
