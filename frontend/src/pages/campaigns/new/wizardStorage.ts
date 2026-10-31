import { isUploadCurrent, STALE_UPLOAD, type WizardSnapshot, type WizardState } from './wizardReducer'

const STORAGE_KEY = 'disparador.nova_campanha'
const VERSION = 2
/** Sem as versões: retoma os dados, sem nada validado e sem base para gravar a configuração. */
const LEGACY_VERSION = 1

interface StoredWizard {
  version: number
  snapshot: WizardSnapshot
}

/** Só o que permite retomar. O CSV e as linhas inválidas têm dados pessoais e ficam de fora. */
function toSnapshot(state: WizardState): WizardSnapshot {
  const { campaignId, details, savedDetails, savedOutcomes, mapping, lastUpload, schedule } = state
  return {
    campaignId,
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
    },
  }
}

const versionOrNull = (value: unknown) =>
  Number.isInteger(value) && (value as number) >= 0 ? (value as number) : null

const isOutcomes = (value: unknown): value is WizardSnapshot['savedOutcomes'] =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

/** Vem de fora: versão ausente ou inválida vale como nunca revisada, e o relatório como vencido. */
function fromStorage(snapshot: WizardSnapshot): WizardSnapshot {
  const reviewedRecipientsVersion = versionOrNull(snapshot.reviewedRecipientsVersion)
  return {
    ...snapshot,
    reviewedRecipientsVersion,
    reviewedConfigVersion: versionOrNull(snapshot.reviewedConfigVersion),
    baseConfigVersion: versionOrNull(snapshot.baseConfigVersion),
    savedOutcomes: isOutcomes(snapshot.savedOutcomes) ? snapshot.savedOutcomes : null,
    refusedSchedule: typeof snapshot.refusedSchedule === 'string' ? snapshot.refusedSchedule : null,
    lastUpload:
      snapshot.lastUpload && reviewedRecipientsVersion === null
        ? { ...snapshot.lastUpload, signature: STALE_UPLOAD }
        : snapshot.lastUpload,
  }
}

export function saveWizard(state: WizardState): void {
  // Sem campanha criada não há o que retomar.
  if (state.campaignId === null) return
  const stored: StoredWizard = { version: VERSION, snapshot: toSnapshot(state) }
  sessionStorage.setItem(STORAGE_KEY, JSON.stringify(stored))
}

export function loadWizard(): WizardSnapshot | null {
  try {
    const stored = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? 'null') as StoredWizard | null
    const known = stored?.version === VERSION || stored?.version === LEGACY_VERSION
    if (stored && known && typeof stored.snapshot?.campaignId === 'number') {
      return fromStorage(stored.snapshot)
    }
  } catch {
    // Conteúdo corrompido é o mesmo que nada salvo.
  }
  return null
}

export function clearWizard(): void {
  sessionStorage.removeItem(STORAGE_KEY)
}
