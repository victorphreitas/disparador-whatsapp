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
  const group = (name: string) => within(screen.getByRole('region', { name }))
  const value = (scope: ReturnType<typeof within>, term: string) =>
    scope.getByText(term, { selector: 'dt' }).nextSibling

  it('agrupa os contadores em resultados, pendentes e excluídos, com denominadores', () => {
    render(
      <CampaignProgress
        campaign={facts('running', { skipped: 4, queued: 1200, sent: 300, delivered: 250, read: 50, failed: 5 })}
      />,
    )

    const region = screen.getByRole('region', { name: 'Progresso do envio' })
    expect(within(region).getByText('Na fila para envio')).toBeInTheDocument()
    expect(within(region).getByText('605 de 1.805 processadas')).toBeInTheDocument()
    expect(within(region).getByText('33,5%')).toBeInTheDocument()
    expect(within(region).getByText('Aceitas: 600 de 1.805 (33,2%)')).toBeInTheDocument()
    expect(within(region).getByRole('progressbar')).toBeInTheDocument()

    const results = group('Resultados')
    expect(results.getAllByRole('term').map((term) => term.textContent)).toEqual([
      'Aceitas pelo provedor',
      'Entregues',
      'Lidas',
      'Aceitas sem confirmação de entrega',
      'Falha definitiva',
      'Resultado desconhecido',
      'Suprimidos no envio',
      'Cancelada',
    ])
    expect(value(results, 'Aceitas pelo provedor')).toHaveTextContent('600 de 1.805 válidas (33,2%)')
    // Entregues compara só com as aceitas; lida conta como entregue.
    expect(value(results, 'Entregues')).toHaveTextContent('300 de 600 aceitas (50%)')
    expect(value(results, 'Lidas')).toHaveTextContent(/^50$/)
    expect(value(results, 'Aceitas sem confirmação de entrega')).toHaveTextContent('300')
    expect(value(results, 'Falha definitiva')).toHaveTextContent('5')

    const pending = group('Envios pendentes')
    expect(pending.getAllByRole('term').map((term) => term.textContent)).toEqual([
      'Na fila',
      'Enviando',
      'Adiada',
    ])
    expect(value(pending, 'Na fila')).toHaveTextContent('1.200')

    const excluded = group('Contatos excluídos')
    expect(value(excluded, 'Ignorados na validação')).toHaveTextContent('4')
  })

  it('status ausente aparece como zero e sem percentual sem base', () => {
    render(<CampaignProgress campaign={facts('draft', {})} />)

    const results = group('Resultados')
    expect(value(results, 'Lidas')).toHaveTextContent('0')
    expect(value(results, 'Aceitas pelo provedor')).toHaveTextContent(/^0$/)
    expect(value(results, 'Entregues')).toHaveTextContent(/^0$/)
  })

  it('válidos ainda não iniciados aparecem como pendentes', () => {
    render(<CampaignProgress campaign={facts('draft', { draft: 3 })} />)

    expect(value(group('Envios pendentes'), 'Válido, não iniciado')).toHaveTextContent('3')
    expect(screen.getByText('Ainda não iniciada: nenhuma mensagem foi enviada.')).toBeInTheDocument()
  })

  it('aceita sem confirmação nunca conta como entregue', () => {
    render(<CampaignProgress campaign={facts('completed', { sent: 4 })} />)

    const results = group('Resultados')
    expect(value(results, 'Aceitas pelo provedor')).toHaveTextContent('4 de 4 válidas (100%)')
    expect(value(results, 'Entregues')).toHaveTextContent('0 de 4 aceitas (0%)')
    const legend = screen.getByRole('list', { name: 'O que significam estes status' })
    expect(within(legend).getByText(/ainda não confirmou a entrega/)).toBeInTheDocument()
  })

  it('fila vazia com nova tentativa futura explica a espera e leva aos adiados', async () => {
    const onShowDeferred = vi.fn()
    render(
      <CampaignProgress campaign={facts('running', { sent: 2, deferred: 3 })} onShowDeferred={onShowDeferred} />,
    )

    expect(screen.getByText('Aguardando próxima tentativa')).toBeInTheDocument()
    const explanation = screen.getByText(/^A fila está vazia, mas a campanha continua em andamento/)
    expect(explanation).toHaveTextContent('3 mensagens adiadas')
    expect(explanation).toHaveTextContent('depois de pelo menos 24 horas')
    // Sem data agregada inventada: a API não a fornece.
    expect(explanation.textContent).not.toMatch(/\d{2}\/\d{2}\/\d{4}/)
    expect(value(group('Envios pendentes'), 'Adiada')).toHaveTextContent('3')

    screen.getByRole('button', { name: 'Ver destinatários adiados' }).click()
    expect(onShowDeferred).toHaveBeenCalledOnce()
  })

  it('fila com adiados cita as causas possíveis sem afirmar uma', () => {
    render(<CampaignProgress campaign={facts('running', { queued: 2, deferred: 1 })} />)

    const explanation = screen.getByText(/^As mensagens na fila saem no ritmo configurado/)
    expect(explanation).toHaveTextContent('horário permitido do dia')
    expect(explanation).toHaveTextContent('Além delas, 1 mensagem adiada')
  })

  it('falha definitiva é explicada e não promete reenvio', () => {
    render(<CampaignProgress campaign={facts('completed', { sent: 3, failed: 2 })} />)

    expect(screen.getByText('Concluída com falhas')).toBeInTheDocument()
    expect(screen.getByText(/2 falhas definitivas: não serão reenviadas\. Veja a aba Falhas\./)).toBeInTheDocument()
    expect(value(group('Resultados'), 'Falha definitiva')).toHaveTextContent('2')
  })

  it('resultado desconhecido não é reenviado e espera o webhook', () => {
    render(<CampaignProgress campaign={facts('completed', { sent: 3, unknown: 1 })} />)

    expect(screen.getByText(/1 envio com resultado desconhecido: o provedor pode ter aceitado\. Não será reenviado/)).toBeInTheDocument()
    expect(value(group('Resultados'), 'Resultado desconhecido')).toHaveTextContent('1')
  })

  it.each([
    ['draft', {}, 'Ainda não iniciada'],
    ['scheduled', { scheduled_at: '2099-01-02T12:00:00Z' }, 'É um envio único: a campanha não se repete.'],
    ['paused', {}, 'Nada sai enquanto estiver pausada: 2 mensagens aguardam a retomada.'],
    ['cancelled', {}, '2 mensagens não foram enviadas e não serão.'],
  ] as const)('%s explica o que acontece com as pendentes', (status, extra, text) => {
    const counts = status === 'cancelled' ? { cancelled: 2 } : status === 'draft' ? { draft: 2 } : { queued: 2 }
    render(<CampaignProgress campaign={facts(status, counts, extra)} />)

    expect(screen.getByText(new RegExp(text.replace(/[.:]/g, '\\$&')))).toBeInTheDocument()
  })

  it('agendada explica início, horário diário e ausência de recorrência', () => {
    render(<CampaignProgress campaign={facts('scheduled', { queued: 2 }, { scheduled_at: '2099-01-02T12:00:00Z' })} />)

    expect(screen.getByText('Agendada para 02/01/2099, 09:00')).toBeInTheDocument()
    expect(
      screen.getByText(
        'O envio começa em 02/01/2099, 09:00, horário de São Paulo, e depois segue só dentro do horário permitido de cada dia. É um envio único: a campanha não se repete.',
      ),
    ).toBeInTheDocument()
  })

  it('retomada antes do início agendado explica que ainda espera o início', () => {
    render(<CampaignProgress campaign={facts('running', { queued: 2 }, { scheduled_at: '2099-01-02T12:00:00Z' })} />)

    expect(screen.getByText('Retomada · aguardando o início agendado para 02/01/2099, 09:00')).toBeInTheDocument()
    expect(screen.getByText(/Retomar não antecipa o início, e a campanha não se repete\./)).toBeInTheDocument()
    expect(screen.queryByText('Na fila para envio')).not.toBeInTheDocument()
  })

  it('pausada antes do início agendado avisa que retomar não antecipa', () => {
    render(<CampaignProgress campaign={facts('paused', { queued: 2 }, { scheduled_at: '2099-01-02T12:00:00Z' })} />)

    expect(screen.getByText('Ao retomar, o envio só começa no início agendado, 02/01/2099, 09:00.')).toBeInTheDocument()
  })

  it('status de campanha desconhecido renderiza e avisa', () => {
    render(<CampaignProgress campaign={facts('archived' as CampaignStatus, { sent: 1 })} />)

    expect(screen.getByText(/A tela não reconhece este status da campanha/)).toBeInTheDocument()
    expect(value(group('Resultados'), 'Aceitas pelo provedor')).toHaveTextContent('1 de 1 válidas (100%)')
  })

  it('provedor real não usa linguagem de simulação; mock usa', () => {
    const { rerender } = render(<CampaignProgress campaign={facts('running', { sent: 1 }, { wa_provider: 'd360' })} />)
    expect(screen.queryByText(/Simulação:/)).not.toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Resultados' })).toBeInTheDocument()

    rerender(<CampaignProgress campaign={facts('running', { sent: 1 }, { wa_provider: 'mock' })} />)
    expect(screen.getByText(/Simulação: nenhum contato recebeu mensagens/)).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Resultados (simulados)' })).toBeInTheDocument()
  })

  it('sem adiados não há atalho para eles', () => {
    render(<CampaignProgress campaign={facts('running', { queued: 1 })} onShowDeferred={vi.fn()} />)

    expect(screen.queryByRole('button', { name: 'Ver destinatários adiados' })).not.toBeInTheDocument()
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
    const { rerender } = render(<CampaignProgress campaign={facts('running', { delivered: 2 })} />)
    expect(screen.queryByRole('list')).not.toBeInTheDocument()

    rerender(
      <CampaignProgress
        campaign={facts('completed', { sent: 1, deferred: 1, unknown: 1, failed: 1, suppressed: 1 })}
      />,
    )

    const legend = screen.getByRole('list', { name: 'O que significam estes status' })
    expect(within(legend).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      expect.stringMatching(/^Aceita pelo provedor: .*ainda não confirmou a entrega/),
      expect.stringMatching(/^Falha definitiva: /),
      expect.stringMatching(/^Adiada: .*uma única vez, após pelo menos 24 horas/),
      expect.stringMatching(/^Suprimido: /),
      expect.stringMatching(/^Resultado desconhecido: .*Não haverá reenvio automático.*webhook/),
    ])
  })
})
