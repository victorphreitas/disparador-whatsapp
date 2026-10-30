import { render, screen, within } from '@testing-library/react'

import type { CampaignStatus, Recipient } from '@/api/campaigns'

import { CampaignProgress } from './CampaignProgress'
import {
  type CampaignFacts,
  describeCampaign,
  formatProgressPercent,
  nextAttemptLabel,
  type RecipientCounts,
  summarizeProgress,
} from './campaignProgress'

function facts(
  status: CampaignStatus,
  counts: RecipientCounts,
  extra: Partial<CampaignFacts> = {},
): CampaignFacts {
  return { status, counts, scheduled_at: null, pause_reason: null, ...extra }
}

// Caso real "Teste E2E B08 - Mock": parecia travado em 75%.
const REAL_CASE = { skipped: 2, sent: 6, failed: 1, deferred: 1 }

describe('summarizeProgress', () => {
  it('conta enviadas como aceitas e ignora as linhas puladas nas válidas', () => {
    expect(
      summarizeProgress({ skipped: 5, queued: 2, sent: 3, delivered: 4, read: 1, failed: 2 }),
    ).toEqual({ valid: 12, sent: 8, failed: 2, percent: (8 / 12) * 100 })
  })

  it('sem válidas fica em zero, sem dividir por zero', () => {
    expect(summarizeProgress({ skipped: 3 })).toEqual({ valid: 0, sent: 0, failed: 0, percent: 0 })
    expect(summarizeProgress({}).percent).toBe(0)
  })

  it('chega a 100% quando todas foram enviadas', () => {
    expect(summarizeProgress({ delivered: 10 }).percent).toBe(100)
  })
})

describe('describeCampaign: estado operacional', () => {
  it.each([
    ['draft', { draft: 3 }, {}, 'Rascunho'],
    ['scheduled', { queued: 3 }, {}, 'Agendada'],
    ['scheduled', { queued: 3 }, { scheduled_at: '2026-11-02T14:31:00Z' }, 'Agendada para 02/11/2026, 11:31'],
    ['running', { sending: 1 }, {}, 'Enviando mensagens'],
    ['running', { sending: 1, queued: 3, draft: 1 }, {}, 'Enviando mensagens'],
    ['running', { sending: 1, deferred: 1 }, {}, 'Enviando mensagens'],
    ['running', { queued: 1, sent: 2 }, {}, 'Na fila para envio'],
    ['running', { queued: 1, deferred: 1 }, {}, 'Na fila para envio'],
    ['running', { queued: 1, draft: 1 }, {}, 'Na fila para envio'],
    ['running', { draft: 2 }, {}, 'Em andamento'],
    ['running', { draft: 1, deferred: 1 }, {}, 'Em andamento'],
    ['running', { sent: 2, deferred: 1 }, {}, 'Aguardando próxima tentativa'],
    ['running', { sent: 2, failed: 1 }, {}, 'Finalizando'],
    ['paused', { queued: 3 }, { pause_reason: 'Erro de conta' }, 'Pausada'],
    ['completed', { sent: 3 }, {}, 'Concluída'],
    ['completed', { sent: 2, failed: 1 }, {}, 'Concluída com falhas'],
    ['completed', { sent: 2, unknown: 1 }, {}, 'Concluída · 1 envio aguardando reconciliação'],
    ['completed', { sent: 2, unknown: 5 }, {}, 'Concluída · 5 envios aguardando reconciliação'],
    [
      'completed',
      { sent: 2, failed: 3, unknown: 5 },
      {},
      'Concluída com falhas · 5 envios aguardando reconciliação',
    ],
    ['completed', { skipped: 3 }, {}, 'Concluída sem envios'],
    ['cancelled', { sent: 3 }, {}, 'Cancelada'],
    ['cancelled', { sent: 3, cancelled: 1 }, {}, 'Cancelada · 1 não enviada'],
    ['cancelled', { draft: 4 }, {}, 'Cancelada · 4 não enviadas'],
  ] as const)('%s com %j e %j: %s', (status, counts, extra, label) => {
    expect(describeCampaign(facts(status, counts, extra)).stateLabel).toBe(label)
  })

  it.each([{ queued: 1 }, { draft: 1 }, { deferred: 1 }, { queued: 1, draft: 1, deferred: 1 }])(
    'sem sending não afirma que está enviando: %j',
    (counts) => {
      expect(describeCampaign(facts('running', counts)).stateLabel).not.toMatch(/enviando/i)
    },
  )

  it('só a pausa traz detalhe', () => {
    const paused = facts('paused', { queued: 1 }, { pause_reason: 'Erro de conta' })
    expect(describeCampaign(paused).stateDetail).toBe('Erro de conta')
    expect(describeCampaign(facts('running', { queued: 1 })).stateDetail).toBeNull()
  })
})

describe('describeCampaign: indicadores', () => {
  it('caso real 8/6/1/1: processa 87,5%, aceita 75% e aguarda a nova tentativa', () => {
    const overview = describeCampaign(facts('running', REAL_CASE))

    expect(overview).toMatchObject({
      valid: 8,
      sent: 6,
      failed: 1,
      deferred: 1,
      pending: 0,
      skipped: 2,
      processed: 7,
      processedPercent: 87.5,
      percent: 75,
      stateLabel: 'Aguardando próxima tentativa',
    })
  })

  it('adiada que falha encerra em 100% com falhas, e aceitas seguem em 75%', () => {
    const overview = describeCampaign(facts('completed', { skipped: 2, sent: 6, failed: 2 }))

    expect(overview).toMatchObject({
      processedPercent: 100,
      percent: 75,
      stateLabel: 'Concluída com falhas',
    })
  })

  it('draft não conta como processada', () => {
    expect(describeCampaign(facts('draft', { draft: 5 }))).toMatchObject({
      valid: 5,
      pending: 5,
      processed: 0,
      processedPercent: 0,
    })
  })

  it('pausada mantém o processamento', () => {
    const overview = describeCampaign(facts('paused', { queued: 2, sent: 2 }))

    expect(overview.processedPercent).toBe(50)
  })

  it('cancelada conta as canceladas como processadas e informa o que não saiu', () => {
    const overview = describeCampaign(facts('cancelled', { sent: 3, cancelled: 7 }))

    expect(overview).toMatchObject({ processedPercent: 100, percent: 30, notSent: 7 })
  })

  it('cancelada com draft não tem nada processado e não promete envio', () => {
    expect(describeCampaign(facts('cancelled', { draft: 4 }))).toMatchObject({
      processedPercent: 0,
      notSent: 4,
      stateLabel: 'Cancelada · 4 não enviadas',
    })
  })

  it('zero válidas fica em 0%, sem dividir por zero', () => {
    for (const counts of [{}, { skipped: 3 }]) {
      expect(describeCampaign(facts('completed', counts))).toMatchObject({
        valid: 0,
        processedPercent: 0,
        percent: 0,
      })
    }
    expect(describeCampaign({ ...facts('running', {}), counts: undefined }).valid).toBe(0)
  })

  it('status futuro fica indeterminado e nunca vira processado', () => {
    const overview = describeCampaign(facts('completed', { sent: 2, em_analise: 2 }))

    expect(overview).toMatchObject({ valid: 4, processed: 2, processedPercent: 50, unclassified: 2 })
    expect(overview.stateLabel).toBe('Concluída')
  })

  it('status futuro não se confunde com o status conhecido unknown', () => {
    const known = describeCampaign(facts('completed', { sent: 1, unknown: 1 }))
    const future = describeCampaign(facts('completed', { sent: 1, nao_mapeado: 1 }))

    expect(known).toMatchObject({ unclassified: 0, processedPercent: 100 })
    expect(future).toMatchObject({ unclassified: 1, processedPercent: 50 })
    expect(future.stateLabel).not.toContain('reconciliação')
  })

  it('campanha só com status futuro não diz que está finalizando', () => {
    expect(describeCampaign(facts('running', { em_analise: 1 })).stateLabel).toBe('Em andamento')
    expect(describeCampaign(facts('running', { em_analise: 1, deferred: 1 })).stateLabel).toBe(
      'Em andamento',
    )
  })

  it('toda linha válida cai em exatamente uma classe', () => {
    const counts = {
      draft: 1,
      queued: 2,
      sending: 3,
      deferred: 4,
      sent: 5,
      delivered: 6,
      read: 7,
      failed: 8,
      suppressed: 9,
      cancelled: 10,
      unknown: 11,
      skipped: 12,
    }
    const { valid, processed, pending, deferred, unclassified } = describeCampaign(
      facts('running', counts),
    )

    expect(processed + pending + deferred + unclassified).toBe(valid)
    expect(valid).toBe(66)
    expect(unclassified).toBe(0)
  })
})

describe('formatProgressPercent', () => {
  it('9.999 de 10.000: o valor real fica intacto e a tela não mostra 100%', () => {
    const overview = describeCampaign(facts('running', { sent: 9999, queued: 1 }))

    expect(overview.processedPercent).toBe((9999 / 10000) * 100)
    expect(formatProgressPercent(overview.processedPercent)).toBe('99,9%')
  })

  it.each([
    [0, '0%'],
    [87.5, '87,5%'],
    [99.9, '99,9%'],
    [100, '100%'],
  ])('%d → %s', (percent, text) => {
    expect(formatProgressPercent(percent)).toBe(text)
  })
})

describe('nextAttemptLabel', () => {
  const NOW = Date.parse('2026-10-30T15:00:00Z')
  const recipient = (fields: Partial<Recipient>) =>
    ({ status: 'deferred', attempts: 1, next_attempt_at: null, ...fields }) as Recipient

  it('data futura é elegibilidade a partir de um horário', () => {
    const row = recipient({ next_attempt_at: '2026-10-31T14:31:00Z' })

    expect(nextAttemptLabel(row, NOW)).toBe('Próxima tentativa: a partir de 31/10/2026, 11:31')
  })

  it('data vencida não afirma que o worker está enviando', () => {
    const row = recipient({ status: 'queued', next_attempt_at: '2026-10-30T14:31:00Z' })

    expect(nextAttemptLabel(row, NOW)).toBe('Elegível para nova tentativa desde 30/10/2026, 11:31')
  })

  it.each([
    ['status sem nova tentativa', { status: 'sent' }],
    ['status final', { status: 'failed' }],
    ['ainda sem tentativa', { status: 'queued', attempts: 0 }],
  ] as const)('%s não mostra data', (_, fields) => {
    const row = recipient({ next_attempt_at: '2026-10-31T14:31:00Z', ...fields })

    expect(nextAttemptLabel(row, NOW)).toBeNull()
  })

  it('sem data não mostra nada', () => {
    expect(nextAttemptLabel(recipient({}), NOW)).toBeNull()
  })
})

describe('CampaignProgress', () => {
  it('mostra estado, processamento, aceitas e os dez contadores em português', () => {
    render(
      <CampaignProgress
        campaign={facts('running', { queued: 1200, sent: 300, delivered: 300, failed: 5 })}
      />,
    )

    const region = screen.getByRole('region', { name: 'Progresso do envio' })
    expect(within(region).getByText('Na fila para envio')).toBeInTheDocument()
    expect(within(region).getByText('605 de 1.805 processadas')).toBeInTheDocument()
    expect(within(region).getByText('33,5%')).toBeInTheDocument()
    expect(within(region).getByText('Aceitas: 600 de 1.805 (33,2%)')).toBeInTheDocument()
    expect(within(region).getByRole('progressbar')).toBeInTheDocument()
    expect(within(region).getAllByRole('term').map((term) => term.textContent)).toEqual([
      'Na fila',
      'Enviando',
      'Enviada',
      'Entregue',
      'Lida',
      'Falhou',
      'Adiada',
      'Suprimido',
      'Desconhecido',
      'Cancelada',
    ])
    expect(within(region).getByText('Na fila').nextSibling).toHaveTextContent('1.200')
  })

  it('status ausente aparece como zero', () => {
    render(<CampaignProgress campaign={facts('draft', {})} />)

    expect(screen.getByText('Lida').nextSibling).toHaveTextContent('0')
  })

  it('caso real explica o que aguarda, com ignorados à parte', () => {
    render(<CampaignProgress campaign={facts('running', REAL_CASE)} />)

    expect(screen.getByText('Aguardando próxima tentativa')).toBeInTheDocument()
    expect(screen.getByText('7 de 8 processadas')).toBeInTheDocument()
    expect(screen.getByText('87,5%')).toBeInTheDocument()
    expect(screen.getByText('Aceitas: 6 de 8 (75%)')).toBeInTheDocument()
    expect(screen.getByText('Pendentes: 0')).toBeInTheDocument()
    expect(screen.getByText('Adiadas: 1')).toBeInTheDocument()
    expect(screen.getByText('Ignorados: 2 (fora das válidas)')).toBeInTheDocument()
  })

  it('o rótulo de aceitas nunca fala em entregue', () => {
    render(<CampaignProgress campaign={facts('running', REAL_CASE)} />)

    expect(screen.getByText(/^Aceitas:/).textContent).not.toMatch(/entregue/i)
  })

  it('completed com failed e unknown comunica os dois', () => {
    render(<CampaignProgress campaign={facts('completed', { sent: 2, failed: 3, unknown: 5 })} />)

    expect(
      screen.getByText('Concluída com falhas · 5 envios aguardando reconciliação'),
    ).toBeInTheDocument()
    expect(screen.getByText('100%')).toBeInTheDocument()
  })

  it('zero válidas mostra 0% e explica', () => {
    render(<CampaignProgress campaign={facts('completed', { skipped: 3 })} />)

    expect(screen.getByText('Concluída sem envios')).toBeInTheDocument()
    expect(screen.getByText('Nenhum destinatário válido para processar')).toBeInTheDocument()
    expect(screen.getByText('0%')).toBeInTheDocument()
    expect(screen.getByText('Ignorados: 3 (fora das válidas)')).toBeInTheDocument()
  })

  it('cancelada com draft mostra o que não saiu e não fala em pendentes', () => {
    render(<CampaignProgress campaign={facts('cancelled', { draft: 4 })} />)

    expect(screen.getByText('Cancelada · 4 não enviadas')).toBeInTheDocument()
    expect(screen.getByText('Não enviadas: 4')).toBeInTheDocument()
    expect(screen.queryByText(/^Pendentes:/)).not.toBeInTheDocument()
    expect(screen.queryByText(/^Adiadas:/)).not.toBeInTheDocument()
  })

  it('9.999 de 10.000 não mostra 100%', () => {
    render(<CampaignProgress campaign={facts('running', { sent: 9999, queued: 1 })} />)

    expect(screen.getByText('99,9%')).toBeInTheDocument()
    expect(screen.queryByText('100%')).not.toBeInTheDocument()
  })

  it('status futuro renderiza, não chega a 100% e é explicado', () => {
    render(<CampaignProgress campaign={facts('completed', { sent: 2, em_analise: 2 })} />)

    expect(screen.getByText('50%')).toBeInTheDocument()
    expect(screen.getByText('Não reconhecidos: 2')).toBeInTheDocument()
    const legend = screen.getByRole('list', { name: 'O que significam estes status' })
    expect(within(legend).getByText(/não contam como processadas/)).toBeInTheDocument()
  })

  it('legenda só aparece para status com contagem', () => {
    const { rerender } = render(<CampaignProgress campaign={facts('running', { sent: 2 })} />)
    expect(screen.queryByRole('list')).not.toBeInTheDocument()

    rerender(
      <CampaignProgress
        campaign={facts('completed', { sent: 1, deferred: 1, unknown: 1, failed: 1, suppressed: 1 })}
      />,
    )

    const legend = screen.getByRole('list', { name: 'O que significam estes status' })
    expect(within(legend).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      expect.stringMatching(/^Falhou: /),
      expect.stringMatching(/^Adiada: .*uma única vez, após pelo menos 24 horas/),
      expect.stringMatching(/^Suprimido: /),
      expect.stringMatching(/^Desconhecido: .*Não haverá reenvio automático.*webhook/),
    ])
  })
})
