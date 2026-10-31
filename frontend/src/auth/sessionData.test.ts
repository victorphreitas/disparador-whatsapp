import { saveWizard } from '@/pages/campaigns/new/wizardStorage'
import { initialWizardState } from '@/pages/campaigns/new/wizardReducer'

import { clearSessionData, WIZARD_STORAGE_KEY } from './sessionData'

describe('clearSessionData', () => {
  it('apaga exatamente o que o assistente grava', () => {
    saveWizard(1, { ...initialWizardState(), campaignId: 7 })
    expect(sessionStorage.getItem(WIZARD_STORAGE_KEY)).not.toBeNull()

    clearSessionData()

    expect(sessionStorage.getItem(WIZARD_STORAGE_KEY)).toBeNull()
  })
})
