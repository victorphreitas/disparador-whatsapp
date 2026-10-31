import { isUploadCurrent, STALE_UPLOAD, type WizardSnapshot, type WizardState } from './wizardReducer'

const STORAGE_KEY = 'disparador.nova_campanha'
const VERSION = 1

interface StoredWizard {
  version: number
  snapshot: WizardSnapshot
}

/** Só o que permite retomar. O CSV e as linhas inválidas têm dados pessoais e ficam de fora. */
function toSnapshot(state: WizardState): WizardSnapshot {
  const { campaignId, details, savedDetails, mapping, lastUpload, schedule } = state
  return {
    campaignId,
    details,
    savedDetails,
    mapping,
    schedule,
    lastUpload: lastUpload && {
      // Recarregar não pode transformar relatório vencido, ou com envio em andamento, em válido.
      signature: isUploadCurrent(state) && !state.uploading ? null : STALE_UPLOAD,
      result: { ...lastUpload.result, sample_invalid: [] },
    },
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
    if (stored?.version === VERSION && typeof stored.snapshot?.campaignId === 'number') {
      return stored.snapshot
    }
  } catch {
    // Conteúdo corrompido é o mesmo que nada salvo.
  }
  return null
}

export function clearWizard(): void {
  sessionStorage.removeItem(STORAGE_KEY)
}
