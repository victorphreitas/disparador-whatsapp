import { WIZARD_STORAGE_KEY as STORAGE_KEY } from '@/auth/sessionData'

import { isUploadCurrent, STALE_UPLOAD, type WizardSnapshot, type WizardState } from './wizardReducer'

/** Antes da 3 não havia dono: sem ele não dá para saber de quem é, e nada é restaurado. */
const VERSION = 3
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

interface StoredWizard {
  version: number
  /** Id do usuário autenticado: a retomada e a chave de criação só valem para ele (D38). */
  owner: number
  snapshot: WizardSnapshot
}

/** Só o que permite retomar. O CSV e as linhas inválidas têm dados pessoais e ficam de fora. */
function toSnapshot(state: WizardState): WizardSnapshot {
  const { campaignId, details, savedDetails, savedOutcomes, mapping, lastUpload, schedule } = state
  return {
    campaignId,
    creationKey: state.creationKey,
    details,
    savedDetails,
    savedOutcomes,
    baseConfigVersion: state.baseConfigVersion,
    mapping,
    schedule,
    refusedSchedule: state.refusedSchedule,
    // Sozinha não autoriza nada: quem libera é o relatório. Serve para explicar a divergência ao voltar.
    reviewedRecipientsVersion: state.reviewedRecipientsVersion,
    reviewedConfigVersion: state.reviewedConfigVersion,
    lastUpload: lastUpload && {
      // Recarregar não pode transformar relatório vencido, ou com envio em andamento, em válido.
      signature: isUploadCurrent(state) && !state.uploading ? null : STALE_UPLOAD,
      result: { ...lastUpload.result, sample_invalid: [] },
      ...(lastUpload.retryFailed ? { retryFailed: true } : {}),
    },
  }
}

const versionOrNull = (value: unknown) =>
  Number.isInteger(value) && (value as number) >= 0 ? (value as number) : null

const creationKeyOrNull = (value: unknown) =>
  typeof value === 'string' && UUID.test(value) ? value : null

const isOutcomes = (value: unknown): value is WizardSnapshot['savedOutcomes'] =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

/** Vem de fora: versão ausente ou inválida vale como nunca revisada, e o relatório como vencido. */
function fromStorage(snapshot: WizardSnapshot): WizardSnapshot {
  const reviewedRecipientsVersion = versionOrNull(snapshot.reviewedRecipientsVersion)
  return {
    ...snapshot,
    creationKey: creationKeyOrNull(snapshot.creationKey),
    reviewedRecipientsVersion,
    reviewedConfigVersion: versionOrNull(snapshot.reviewedConfigVersion),
    baseConfigVersion: versionOrNull(snapshot.baseConfigVersion),
    savedOutcomes: isOutcomes(snapshot.savedOutcomes) ? snapshot.savedOutcomes : null,
    refusedSchedule: typeof snapshot.refusedSchedule === 'string' ? snapshot.refusedSchedule : null,
    // Falha registrada também vence a assinatura guardada: armazenamento adulterado não libera a revisão.
    lastUpload:
      snapshot.lastUpload && (reviewedRecipientsVersion === null || snapshot.lastUpload.retryFailed === true)
        ? { ...snapshot.lastUpload, signature: STALE_UPLOAD }
        : snapshot.lastUpload,
  }
}

export function saveWizard(owner: number, state: WizardState): void {
  // Sem campanha e sem criação em aberto não há o que retomar.
  if (state.campaignId === null && state.creationKey === null) return
  const stored: StoredWizard = { version: VERSION, owner, snapshot: toSnapshot(state) }
  sessionStorage.setItem(STORAGE_KEY, JSON.stringify(stored))
}

const isRestorable = ({ campaignId, creationKey }: WizardSnapshot) =>
  typeof campaignId === 'number' || (campaignId === null && creationKeyOrNull(creationKey) !== null)

export function loadWizard(owner: number): WizardSnapshot | null {
  try {
    const stored = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? 'null') as StoredWizard | null
    if (stored === null) return null
    // De outra conta, ou sem dono conhecido: some aqui, para a chave nunca ser reaproveitada.
    if (stored.owner !== owner || stored.version !== VERSION) {
      clearWizard()
      return null
    }
    if (stored.snapshot && isRestorable(stored.snapshot)) return fromStorage(stored.snapshot)
  } catch {
    // Conteúdo corrompido é o mesmo que nada salvo.
  }
  return null
}

export function clearWizard(): void {
  sessionStorage.removeItem(STORAGE_KEY)
}
