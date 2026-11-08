import { ApiError } from '@/api/client'

import { actionImpact, availableActions, classifyActionError } from './campaignControls'

describe('availableActions', () => {
  it.each([
    ['draft', ['cancel']],
    ['scheduled', ['pause', 'cancel']],
    ['running', ['pause', 'cancel']],
    ['paused', ['resume', 'cancel']],
    ['completed', []],
    ['cancelled', []],
    ['status_novo', []],
  ])('%s → %j', (status, actions) => {
    expect(availableActions(status)).toEqual(actions)
  })
})

describe('actionImpact', () => {
  it('separa pendentes canceláveis, em envio, aceitas e rascunho', () => {
    expect(
      actionImpact({
        counts: { queued: 2, deferred: 1, sending: 4, sent: 1, delivered: 2, read: 3, draft: 5, failed: 9 },
      }),
    ).toEqual({ pending: 3, sending: 4, accepted: 6, draft: 5 })
  })

  it('sem contagens é tudo zero', () => {
    expect(actionImpact({ counts: undefined })).toEqual({ pending: 0, sending: 0, accepted: 0, draft: 0 })
  })
})

describe('classifyActionError', () => {
  it('409 é conflito de estado, com a mensagem do servidor', () => {
    expect(classifyActionError(new ApiError(409, 'invalid_transition', 'Mudou.'))).toEqual({
      kind: 'conflict',
      message: 'Mudou.',
    })
  })

  it('403 é permissão', () => {
    expect(classifyActionError(new ApiError(403, 'http_error', 'x')).kind).toBe('forbidden')
  })

  it.each([new ApiError(0, 'network_error', 'Sem rede.'), new ApiError(500, 'internal', 'Erro.'), new Error('')])(
    'rede, 5xx e erro qualquer têm resultado desconhecido',
    (error) => {
      expect(classifyActionError(error).kind).toBe('unknown')
    },
  )
})
