import { ApiError } from '@/api/client'

import { isCampaignNotDraft, recoveryFor } from './wizardRecovery'

const apiError = (status: number, code: string) => new ApiError(status, code, 'Mensagem da API.')

describe('recoveryFor', () => {
  it.each([
    [409, 'recipients_changed', 'revalidate'],
    [409, 'campaign_config_changed', 'review_config'],
    [409, 'template_changed', 'revalidate'],
    [409, 'template_not_approved', 'revalidate'],
    [409, 'template_category_unsupported', 'revalidate'],
    [409, 'budget_exceeded', 'budget'],
    [422, 'no_valid_recipients', 'revalidate'],
    [422, 'scheduled_in_past', 'schedule'],
    [409, 'campaign_not_draft', 'stop'],
  ])('%i %s → %s', (status, code, action) => {
    const recovery = recoveryFor(apiError(status, code))

    expect(recovery.action).toBe(action)
    expect(recovery.title).not.toBe('')
    expect(recovery.message).toBe('Mensagem da API.')
  })

  it.each([
    ['queda de conexão', new ApiError(0, 'network_error', 'Não foi possível conectar à API.')],
    ['erro do servidor', apiError(500, 'http_error')],
    ['gateway', apiError(504, 'http_error')],
    ['erro inesperado', new TypeError('quebrou')],
  ])('%s é ambíguo: confere o estado antes de permitir nova tentativa', (_, error) => {
    expect(recoveryFor(error).action).toBe('verify_start')
  })

  it('recusa desconhecida mostra a mensagem, sem inventar ação', () => {
    expect(recoveryFor(apiError(422, 'validation_error'))).toMatchObject({
      action: 'none',
      message: 'Mensagem da API.',
    })
  })

  it('reconhece campanha fora de rascunho', () => {
    expect(isCampaignNotDraft(apiError(409, 'campaign_not_draft'))).toBe(true)
    expect(isCampaignNotDraft(apiError(409, 'template_changed'))).toBe(false)
    expect(isCampaignNotDraft(new Error('x'))).toBe(false)
  })
})
