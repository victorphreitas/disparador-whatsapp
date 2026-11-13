import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

import { Providers } from '@/app/Providers'
import { setToken } from '@/auth/tokenStore'

import { initialWizardState } from './new/wizardReducer'
import { saveWizard } from './new/wizardStorage'

import { CampaignDetailPage } from './CampaignDetailPage'
import { bodytechFunnel } from './funnelFixture'

const POLL_MS = 20

vi.mock('@/lib/env', async (original) => {
  const module = await original<typeof import('@/lib/env')>()
  return { env: { ...module.env, pollIntervalMs: 20 } }
})

const USER = {
  id: 1,
  email: 'ana@exemplo.com',
  name: 'Ana',
  role: 'admin',
  is_active: true,
  created_at: '2026-10-30T00:00:00Z',
}

const CAMPAIGN = {
  id: 7,
  name: 'Bodytech',
  description: null,
  status: 'running',
  wa_provider: 'mock',
  scheduled_at: null,
  rate_per_second: '2.00',
  send_window_start: '09:00:00',
  send_window_end: '20:00:00',
  approved_by: 1,
  approved_by_name: 'Ana Admin',
  approved_at: '2026-10-30T14:31:00Z',
  pause_reason: null,
  started_at: '2026-10-30T14:31:00Z',
  finished_at: null,
  button_outcomes: {},
  budget_cap_usd: null,
  estimated_cost_usd: null,
  config_version: 1,
  counts: { queued: 2, sent: 2 },
}

const RECIPIENT = {
  id: 1,
  status: 'failed',
  raw_phone: '21987654101',
  attempts: 2,
  last_error_code: 131026,
  error_title_pt: 'Mensagem não entregável',
  error_action_pt: 'O contato foi suprimido.',
  sent_at: '2026-10-30T14:31:00Z',
  delivered_at: null,
  read_at: null,
  failed_at: '2026-10-30T14:32:00Z',
  contact: { id: 3, name: 'Bruno Lima', phone_e164: '5521987654101', attributes: {} },
}

const FAILURE = {
  code: 131026,
  title_pt: 'Mensagem não entregável',
  kind: 'SUPPRESS_CONTACT',
  count: 12,
  recommended_action_pt: 'O contato foi suprimido.',
}

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status })
}

interface Stub {
  campaign?: () => unknown
  user?: typeof USER
  recipient?: unknown
  health?: unknown
  /** Resposta de pause/resume/cancel; o padrão devolve a campanha no novo status. */
  action?: (name: 'pause' | 'resume' | 'cancel') => Response | Promise<Response>
}

function stubApi({
  campaign = () => CAMPAIGN,
  user = USER,
  recipient = RECIPIENT,
  health = { status: 'ok', provider: 'mock', sandbox: true },
  action,
}: Stub = {}) {
  const fetchMock = vi.fn<typeof fetch>(async (input) => {
    const { pathname } = new URL(String(input))
    if (pathname === '/auth/me') return json(user)
    if (pathname === '/health') return json(health)
    if (pathname === '/campaigns/7/recipients') {
      return json({ items: [recipient], total: 1, page: 1, page_size: 50 })
    }
    if (pathname === '/campaigns/7/recipients/report.csv') return new Response('linha;telefone\n')
    if (pathname === '/campaigns/7/failures') return json([FAILURE])
    if (pathname === '/campaigns/7/funnel') return json(bodytechFunnel())
    const name = /^\/campaigns\/7\/(pause|resume|cancel)$/.exec(pathname)?.[1] as
      | 'pause'
      | 'resume'
      | 'cancel'
      | undefined
    if (name && action) return action(name)
    if (pathname === '/campaigns/7/pause') return json({ ...CAMPAIGN, status: 'paused' })
    if (pathname === '/campaigns/7/resume') return json(CAMPAIGN)
    if (pathname === '/campaigns/7/cancel') return json({ ...CAMPAIGN, status: 'cancelled' })
    if (pathname === '/campaigns/7') return json(campaign())
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const calls = (fetchMock: ReturnType<typeof stubApi>, path: string, method = 'GET') =>
  fetchMock.mock.calls.filter(
    ([url, init]) => new URL(String(url)).pathname === path && init?.method === method,
  )

function renderPage() {
  setToken('valido')
  return render(
    <Providers>
      <MemoryRouter initialEntries={['/campanhas/7']}>
        <Routes>
          <Route path="/campanhas/:id" element={<CampaignDetailPage />} />
        </Routes>
      </MemoryRouter>
    </Providers>,
  )
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

describe('estado operacional', () => {
  it('detalhe usa o estado derivado sem mudar o badge', async () => {
    stubApi({
      campaign: () => ({ ...CAMPAIGN, counts: { skipped: 2, sent: 6, failed: 1, deferred: 1 } }),
    })
    renderPage()

    expect(await screen.findByText('Aguardando próxima tentativa')).toBeInTheDocument()
    expect(screen.getByText('Em andamento')).toBeInTheDocument()
    expect(screen.getByText('87,5%')).toBeInTheDocument()
    expect(screen.getByText('Aceitas: 6 de 8 (75%)')).toBeInTheDocument()
  })

  it('motivo da pausa aparece uma vez só, no alerta', async () => {
    stubApi({
      campaign: () => ({ ...CAMPAIGN, status: 'paused', pause_reason: 'Erro de conta' }),
    })
    renderPage()

    expect(await screen.findByText('Erro de conta')).toBeInTheDocument()
    expect(screen.getAllByText('Erro de conta')).toHaveLength(1)
  })
})

describe('polling', () => {
  it.each(['running', 'scheduled'])('fica ligado com status %s', async (status) => {
    const fetchMock = stubApi({ campaign: () => ({ ...CAMPAIGN, status }) })
    renderPage()

    await screen.findByRole('heading', { name: 'Bodytech' })

    await waitFor(() => expect(calls(fetchMock, '/campaigns/7').length).toBeGreaterThan(3))
    await waitFor(() =>
      expect(calls(fetchMock, '/campaigns/7/recipients').length).toBeGreaterThan(3),
    )
  })

  it.each(['draft', 'paused', 'completed', 'cancelled'])(
    'fica desligado com status %s',
    async (status) => {
      const fetchMock = stubApi({ campaign: () => ({ ...CAMPAIGN, status }) })
      renderPage()

      await screen.findByRole('heading', { name: 'Bodytech' })
      await screen.findByText('Bruno Lima')
      await wait(POLL_MS * 5)

      expect(calls(fetchMock, '/campaigns/7')).toHaveLength(1)
      expect(calls(fetchMock, '/campaigns/7/recipients')).toHaveLength(1)
    },
  )

  it('desliga sozinho quando a campanha termina e atualiza a tela', async () => {
    let requests = 0
    const fetchMock = stubApi({
      campaign: () => {
        requests += 1
        return requests < 3 ? CAMPAIGN : { ...CAMPAIGN, status: 'completed' }
      },
    })
    renderPage()

    expect(await screen.findAllByText('Concluída')).toHaveLength(2)
    await wait(POLL_MS * 5)

    expect(calls(fetchMock, '/campaigns/7')).toHaveLength(3)
  })
})

describe('cabeçalho', () => {
  it('mostra provedor, aprovação, janela e ritmo', async () => {
    stubApi()
    renderPage()

    expect(await screen.findByText('Simulação (mock)')).toBeInTheDocument()
    expect(screen.getByText('Ana Admin em 30/10/2026, 11:31')).toBeInTheDocument()
    expect(screen.getByText('Horário permitido (diário)')).toBeInTheDocument()
    expect(screen.getByText('09:00 às 20:00')).toBeInTheDocument()
    expect(screen.getByText('2 msgs/s')).toBeInTheDocument()
  })

  it('sem janela e ritmo próprios mostra o padrão do sistema', async () => {
    stubApi({
      campaign: () => ({
        ...CAMPAIGN,
        rate_per_second: null,
        send_window_start: null,
        send_window_end: null,
      }),
    })
    renderPage()

    expect(await screen.findAllByText('Padrão do sistema')).toHaveLength(2)
  })

  it('alerta no topo com o motivo da pausa', async () => {
    stubApi({
      campaign: () => ({ ...CAMPAIGN, status: 'paused', pause_reason: 'Erro de conta: bloqueada' }),
    })
    renderPage()

    expect(await screen.findByRole('alert')).toHaveTextContent('Erro de conta: bloqueada')
  })

  it('campanha inexistente mostra o erro', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>(async (input) =>
        new URL(String(input)).pathname === '/auth/me'
          ? json(USER)
          : json({ error: { code: 'campaign_not_found', message: 'Campanha não encontrada.' } }, 404),
      ),
    )
    renderPage()

    expect(await screen.findByRole('alert')).toHaveTextContent('Campanha não encontrada.')
  })
})

describe('provedor da campanha', () => {
  const header = async () => {
    const facts = (await screen.findByText('Provedor')).closest('div') as HTMLElement
    return within(facts)
  }

  it('mock é simulação, nunca sandbox', async () => {
    stubApi()
    renderPage()

    const facts = await header()
    expect(facts.getByText('Simulação (mock)')).toBeInTheDocument()
    expect(facts.getByText('SIMULAÇÃO')).toBeInTheDocument()
    expect(facts.queryByText('SANDBOX')).not.toBeInTheDocument()
    expect(screen.getByText(/Simulação: nenhum contato recebeu mensagens/)).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Resultados (simulados)' })).toBeInTheDocument()
  })

  it('360dialog no sandbox mostra SANDBOX, sem linguagem de simulação', async () => {
    stubApi({
      campaign: () => ({ ...CAMPAIGN, wa_provider: 'd360' }),
      health: { status: 'ok', provider: 'd360', sandbox: true },
    })
    renderPage()

    const facts = await header()
    expect(facts.getByText('360dialog')).toBeInTheDocument()
    expect(await facts.findByText('SANDBOX')).toBeInTheDocument()
    expect(facts.queryByText('SIMULAÇÃO')).not.toBeInTheDocument()
    expect(screen.queryByText(/Simulação: nenhum contato/)).not.toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Resultados' })).toBeInTheDocument()
  })

  it('360dialog com /health de outro provedor não afirma o ambiente', async () => {
    const fetchMock = stubApi({ campaign: () => ({ ...CAMPAIGN, wa_provider: 'd360' }) })
    renderPage()

    const facts = await header()
    await waitFor(() => expect(calls(fetchMock, '/health')).not.toHaveLength(0))
    expect(facts.getByText('360dialog')).toBeInTheDocument()
    expect(facts.getByText('360dialog: ambiente não confirmado nesta tela.')).toBeInTheDocument()
    expect(facts.queryByText('SANDBOX')).not.toBeInTheDocument()
    expect(facts.queryByText('SIMULAÇÃO')).not.toBeInTheDocument()
  })

  it('início agendado é rotulado como início, não como repetição', async () => {
    stubApi({ campaign: () => ({ ...CAMPAIGN, status: 'scheduled', scheduled_at: '2099-01-02T12:00:00Z' }) })
    renderPage()

    expect(await screen.findByText('Início agendado')).toBeInTheDocument()
    expect(screen.queryByText('Agendada para')).not.toBeInTheDocument()
    expect(screen.getAllByText(/não se repete/).length).toBeGreaterThan(0)
  })
})

describe('destinatários adiados', () => {
  const DEFERRED = { ...CAMPAIGN, counts: { sent: 6, deferred: 2 } }

  it('atalho abre a lista filtrada pelos adiados e move o foco', async () => {
    const fetchMock = stubApi({ campaign: () => DEFERRED })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('tab', { name: 'Falhas' }))
    await user.click(screen.getByRole('button', { name: 'Ver destinatários adiados' }))

    expect(screen.getByRole('tab', { name: 'Destinatários' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tabpanel', { name: 'Destinatários' })).toHaveFocus()
    expect(screen.getByRole('combobox', { name: 'Filtrar destinatários por status' })).toHaveTextContent(
      'Adiada',
    )
    await waitFor(() =>
      expect(
        calls(fetchMock, '/campaigns/7/recipients').some(
          ([url]) => new URL(String(url)).searchParams.get('status') === 'deferred',
        ),
      ).toBe(true),
    )
  })

  it('sem adiados não há atalho', async () => {
    stubApi()
    renderPage()

    await screen.findByText('Bruno Lima')
    expect(screen.queryByRole('button', { name: 'Ver destinatários adiados' })).not.toBeInTheDocument()
  })
})

describe('ações', () => {
  it('pausa só depois de confirmar', async () => {
    const fetchMock = stubApi()
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Pausar' }))
    const dialog = await screen.findByRole('dialog')
    expect(calls(fetchMock, '/campaigns/7/pause', 'POST')).toHaveLength(0)

    await user.click(within(dialog).getByRole('button', { name: 'Pausar' }))

    await waitFor(() => expect(calls(fetchMock, '/campaigns/7/pause', 'POST')).toHaveLength(1))
  })

  it('campanha pausada oferece retomar, não pausar', async () => {
    const fetchMock = stubApi({ campaign: () => ({ ...CAMPAIGN, status: 'paused' }) })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Retomar' }))
    await user.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Retomar' }),
    )

    await waitFor(() => expect(calls(fetchMock, '/campaigns/7/resume', 'POST')).toHaveLength(1))
    expect(screen.queryByRole('button', { name: 'Pausar' })).not.toBeInTheDocument()
  })

  it('cancela com confirmação', async () => {
    const fetchMock = stubApi()
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Cancelar' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Cancelar campanha' }))

    await waitFor(() => expect(calls(fetchMock, '/campaigns/7/cancel', 'POST')).toHaveLength(1))
  })

  it('campanha encerrada não tem ações', async () => {
    stubApi({ campaign: () => ({ ...CAMPAIGN, status: 'completed' }) })
    renderPage()

    await screen.findAllByText('Concluída')
    expect(screen.queryByRole('button', { name: 'Cancelar' })).not.toBeInTheDocument()
  })

  it('operador acompanha, mas não age', async () => {
    stubApi({ user: { ...USER, role: 'operator' } })
    renderPage()

    await screen.findByText('Em andamento')
    await screen.findByText('Bruno Lima')
    expect(screen.queryByRole('button', { name: 'Pausar' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancelar' })).not.toBeInTheDocument()
  })
})

describe('abas', () => {
  it('destinatários: telefone mascarado, tentativas, erro em português e horários', async () => {
    stubApi()
    renderPage()

    const row = (await screen.findByText('Bruno Lima')).closest('tr') as HTMLElement
    expect(within(row).getByText('5521*****4101')).toBeInTheDocument()
    expect(within(row).getByText('Falha definitiva')).toBeInTheDocument()
    expect(within(row).getByText(/131026/)).toBeInTheDocument()
    expect(within(row).getByText('Mensagem não entregável')).toBeInTheDocument()
    expect(within(row).getByText('Aceita: 30/10/2026, 11:31')).toBeInTheDocument()
    expect(within(row).queryByText('5521987654101')).not.toBeInTheDocument()
  })

  it('destinatário adiado mostra quando volta a ser elegível', async () => {
    stubApi({
      recipient: {
        ...RECIPIENT,
        status: 'deferred',
        attempts: 1,
        failed_at: null,
        next_attempt_at: '2099-01-02T14:31:00Z',
      },
    })
    renderPage()

    const row = (await screen.findByText('Bruno Lima')).closest('tr') as HTMLElement
    expect(within(row).getByText('Aceita: 30/10/2026, 11:31')).toBeInTheDocument()
    expect(
      within(row).getByText('Próxima tentativa: a partir de 02/01/2099, 11:31'),
    ).toBeInTheDocument()
  })

  it('tentativa vencida aparece como elegível, sem dizer que está em envio', async () => {
    stubApi({
      recipient: {
        ...RECIPIENT,
        status: 'queued',
        attempts: 1,
        sent_at: null,
        failed_at: null,
        next_attempt_at: '2020-01-02T14:31:00Z',
      },
    })
    renderPage()

    const row = (await screen.findByText('Bruno Lima')).closest('tr') as HTMLElement
    expect(
      within(row).getByText('Elegível para nova tentativa desde 02/01/2020, 11:31'),
    ).toBeInTheDocument()
  })

  it('destinatário sem nova tentativa não mostra a data', async () => {
    stubApi({ recipient: { ...RECIPIENT, next_attempt_at: '2099-01-02T14:31:00Z' } })
    renderPage()

    const row = (await screen.findByText('Bruno Lima')).closest('tr') as HTMLElement
    expect(within(row).queryByText(/Próxima tentativa|Elegível/)).not.toBeInTheDocument()
  })

  it('filtro de status vai para a API e para o CSV', async () => {
    const fetchMock = stubApi({ campaign: () => ({ ...CAMPAIGN, status: 'completed' }) })
    URL.createObjectURL = vi.fn(() => 'blob:x')
    URL.revokeObjectURL = vi.fn()
    const user = userEvent.setup()
    renderPage()

    await screen.findByText('Bruno Lima')
    await user.click(screen.getByRole('combobox', { name: 'Filtrar destinatários por status' }))
    await user.click(await screen.findByRole('option', { name: 'Falha definitiva' }))
    await waitFor(() =>
      expect(String(fetchMock.mock.calls.at(-1)?.[0])).toContain('status=failed'),
    )

    await user.click(screen.getByRole('button', { name: 'Exportar CSV' }))

    await waitFor(() => expect(URL.createObjectURL).toHaveBeenCalled())
    const [url] = calls(fetchMock, '/campaigns/7/recipients/report.csv')[0]
    expect(new URL(String(url)).searchParams.get('status')).toBe('failed')
  })

  it('falhas agrupadas com significado e ação', async () => {
    stubApi()
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('tab', { name: 'Falhas' }))

    const row = (await screen.findByText('12')).closest('tr') as HTMLElement
    expect(within(row).getByText('131026')).toBeInTheDocument()
    expect(within(row).getByText('Mensagem não entregável')).toBeInTheDocument()
    expect(within(row).getByText('O contato foi suprimido.')).toBeInTheDocument()
  })

  it('aba Funil mostra o funil do servidor (cenário Bodytech)', async () => {
    const fetchMock = stubApi()
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('tab', { name: 'Funil' }))

    const funnel = await screen.findByRole('region', { name: 'Funil' })
    expect(within(funnel).getByText('79,3% das aceitas')).toBeInTheDocument()
    expect(within(funnel).getByText('69,2% das respostas')).toBeInTheDocument()
    expect(screen.getByText('Simulação')).toBeInTheDocument()
    expect(calls(fetchMock, '/campaigns/7/funnel')).not.toHaveLength(0)
  })
})

/** Campanha que muda de status como o servidor: a ação grava e o GET seguinte devolve o novo estado. */
function statefulCampaign(initial: Record<string, unknown>) {
  let current = { ...CAMPAIGN, ...initial }
  const next: Record<'pause' | 'resume' | 'cancel', string> = {
    pause: 'paused',
    resume: 'running',
    cancel: 'cancelled',
  }
  return {
    campaign: () => current,
    action: (name: 'pause' | 'resume' | 'cancel') => {
      current = { ...current, status: next[name] }
      return json(current)
    },
  }
}

const actionButtons = () =>
  ['Pausar', 'Retomar', 'Cancelar'].filter((name) => screen.queryByRole('button', { name }))

describe('ações por status', () => {
  it.each([
    ['draft', ['Cancelar']],
    ['scheduled', ['Pausar', 'Cancelar']],
    ['running', ['Pausar', 'Cancelar']],
    ['paused', ['Retomar', 'Cancelar']],
    ['completed', []],
    ['cancelled', []],
    ['archived', []],
  ])('%s mostra só %j', async (status, expected) => {
    stubApi({ campaign: () => ({ ...CAMPAIGN, status }) })
    renderPage()

    await screen.findByText('Configuração de envio')
    expect(actionButtons()).toEqual(expected)
  })

  it('operador vê o motivo de não ter ações', async () => {
    stubApi({ user: { ...USER, role: 'operator' } })
    renderPage()

    expect(
      await screen.findByText('Seu perfil acompanha a campanha, mas não pode pausar, retomar ou cancelar.'),
    ).toBeInTheDocument()
    expect(actionButtons()).toEqual([])
  })

  it('campanha encerrada não mostra aviso de perfil nem ações', async () => {
    stubApi({ user: { ...USER, role: 'operator' }, campaign: () => ({ ...CAMPAIGN, status: 'completed' }) })
    renderPage()

    await screen.findByText('Configuração de envio')
    expect(screen.queryByText(/Seu perfil acompanha/)).not.toBeInTheDocument()
  })
})

describe('pausar', () => {
  it('explica o efeito real, sem prometer interromper o que já foi autorizado', async () => {
    stubApi({ campaign: () => ({ ...CAMPAIGN, counts: { queued: 3, deferred: 1, sending: 2, sent: 4 } }) })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Pausar' }))
    const dialog = within(await screen.findByRole('dialog'))
    expect(dialog.getByText('Nenhuma mensagem nova é autorizada ao provedor até você retomar.')).toBeInTheDocument()
    const effects = within(dialog.getByRole('list', { name: 'O que acontece' }))
    expect(
      effects.getByText(/^2 mensagens estão em envio agora: um pedido já autorizado ao provedor não é interrompido pela pausa/),
    ).toBeInTheDocument()
    expect(effects.getByText('4 pendentes ficam (na fila ou adiadas) aguardando a retomada.')).toBeInTheDocument()
    expect(effects.getByText(/^4 mensagens já aceitas pelo provedor não mudam/)).toBeInTheDocument()
    expect(dialog.getByRole('button', { name: 'Voltar' })).toBeInTheDocument()
  })

  it('agendada explica que não começa enquanto pausada', async () => {
    stubApi({ campaign: () => ({ ...CAMPAIGN, status: 'scheduled', scheduled_at: '2099-01-02T12:00:00Z' }) })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Pausar' }))
    expect(
      within(await screen.findByRole('dialog')).getByText(/A campanha agendada não começa enquanto estiver pausada/),
    ).toBeInTheDocument()
  })

  it('sucesso: carregando, um único pedido, estado da resposta e confirmação', async () => {
    const server = statefulCampaign({ status: 'running' })
    let release: () => void = () => {}
    const fetchMock = stubApi({
      campaign: server.campaign,
      action: (name) =>
        new Promise((resolve) => {
          release = () => resolve(server.action(name))
        }),
    })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Pausar' }))
    const dialog = within(await screen.findByRole('dialog'))
    const confirm = dialog.getByRole('button', { name: 'Pausar' })
    await user.dblClick(confirm)

    expect(confirm).toBeDisabled()
    expect(dialog.getByRole('button', { name: 'Voltar' })).toBeDisabled()
    expect(calls(fetchMock, '/campaigns/7/pause', 'POST')).toHaveLength(1)

    release()

    expect(
      await screen.findByText('Campanha pausada. Nenhuma mensagem nova sai até você retomar.'),
    ).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(await screen.findByRole('button', { name: 'Retomar' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Pausar' })).not.toBeInTheDocument()
    expect(calls(fetchMock, '/campaigns/7/pause', 'POST')).toHaveLength(1)
  })

  it('erro de rede mantém o diálogo, explica e relê o estado', async () => {
    const fetchMock = stubApi({
      action: () => {
        throw new TypeError('Failed to fetch')
      },
    })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Pausar' }))
    const dialog = within(await screen.findByRole('dialog'))
    const gets = calls(fetchMock, '/campaigns/7').length
    await user.click(dialog.getByRole('button', { name: 'Pausar' }))

    expect(
      await dialog.findByText(
        'Não foi possível pausar a campanha: Não foi possível conectar à API. O estado foi relido; confira antes de tentar de novo.',
      ),
    ).toBeInTheDocument()
    expect(dialog.getByRole('button', { name: 'Pausar' })).toBeEnabled()
    await waitFor(() => expect(calls(fetchMock, '/campaigns/7').length).toBeGreaterThan(gets))
  })

  it('409: avisa que o estado mudou, fecha e mostra o estado atual', async () => {
    let current: Record<string, unknown> = CAMPAIGN
    stubApi({
      campaign: () => current,
      action: () => {
        current = { ...CAMPAIGN, status: 'completed' }
        return json(
          { error: { code: 'invalid_transition', message: "Não é possível passar a campanha de 'concluída' para 'pausada'." } },
          409,
        )
      },
    })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Pausar' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Pausar' }))

    expect(await screen.findByText(/^A campanha mudou de estado e a ação não foi aplicada/)).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await waitFor(() => expect(actionButtons()).toEqual([]))
  })

  it('403: informa a falta de permissão', async () => {
    stubApi({ action: () => json({ detail: 'Você não tem permissão para esta ação.' }, 403) })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Pausar' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Pausar' }))

    expect(await screen.findByText('Seu usuário não tem permissão para esta ação.')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })
})

describe('retomar', () => {
  it('explica janela, ritmo, limites e o motivo da pausa', async () => {
    stubApi({
      campaign: () => ({ ...CAMPAIGN, status: 'paused', pause_reason: 'Limite de custo atingido', counts: { queued: 5 } }),
    })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Retomar' }))
    const effects = within(within(await screen.findByRole('dialog')).getByRole('list', { name: 'O que acontece' }))
    expect(effects.getByText(/^5 pendentes voltam a poder sair/)).toBeInTheDocument()
    expect(
      effects.getByText(
        'Ritmo de 2 msgs/s, só dentro do horário permitido (09:00 às 20:00) de cada dia, respeitando o limite diário de contatos e o teto de orçamento.',
      ),
    ).toBeInTheDocument()
    expect(effects.getByText(/^Motivo da pausa: “Limite de custo atingido”/)).toBeInTheDocument()
  })

  it('sucesso antes do início agendado avisa que nada sai antes dele', async () => {
    const server = statefulCampaign({ status: 'paused', scheduled_at: '2099-01-02T12:00:00Z' })
    stubApi(server)
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Retomar' }))
    const dialog = within(await screen.findByRole('dialog'))
    expect(dialog.getByText('O início agendado continua valendo: nada sai antes de 02/01/2099, 09:00.')).toBeInTheDocument()
    await user.click(dialog.getByRole('button', { name: 'Retomar' }))

    expect(
      await screen.findByText('Campanha retomada. O envio começa no início agendado, 02/01/2099, 09:00.'),
    ).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Pausar' })).toBeInTheDocument()
  })

  it('erro 5xx mantém o diálogo com a mensagem do servidor', async () => {
    stubApi({
      campaign: () => ({ ...CAMPAIGN, status: 'paused' }),
      action: () => json({ error: { code: 'internal', message: 'Erro interno.' } }, 500),
    })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Retomar' }))
    const dialog = within(await screen.findByRole('dialog'))
    await user.click(dialog.getByRole('button', { name: 'Retomar' }))

    expect(await dialog.findByRole('alert')).toHaveTextContent(/^Não foi possível retomar a campanha:/)
  })
})

describe('cancelar', () => {
  it('separa pendentes, em envio e já aceitas; não promete cancelar o que o provedor aceitou', async () => {
    stubApi({
      campaign: () => ({ ...CAMPAIGN, counts: { queued: 2, deferred: 1, sending: 1, sent: 1, delivered: 1, read: 1 } }),
    })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Cancelar' }))
    const dialog = within(await screen.findByRole('dialog'))
    expect(dialog.getByText(/não pode ser desfeito/)).toBeInTheDocument()
    const effects = within(dialog.getByRole('list', { name: 'O que acontece' }))
    expect(effects.getByText('3 pendentes (na fila ou adiadas) serão canceladas e não serão enviadas.')).toBeInTheDocument()
    expect(effects.getByText(/^1 mensagem está em envio agora: .*não é interrompido pelo cancelamento/)).toBeInTheDocument()
    expect(
      effects.getByText('3 mensagens já aceitas pelo provedor não podem ser canceladas e ainda podem ser entregues e lidas.'),
    ).toBeInTheDocument()
    expect(dialog.getByRole('button', { name: 'Manter campanha' })).toBeInTheDocument()
  })

  it('só com aceitas não fala em pendentes', async () => {
    stubApi({ campaign: () => ({ ...CAMPAIGN, counts: { sent: 2 } }) })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Cancelar' }))
    const effects = within(within(await screen.findByRole('dialog')).getByRole('list', { name: 'O que acontece' }))
    expect(effects.queryByText(/pendente/)).not.toBeInTheDocument()
    expect(effects.getByText(/^2 mensagens já aceitas pelo provedor não podem ser canceladas/)).toBeInTheDocument()
  })

  it('rascunho: nada foi enviado', async () => {
    stubApi({ campaign: () => ({ ...CAMPAIGN, status: 'draft', counts: { draft: 4 } }) })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Cancelar' }))
    expect(
      within(await screen.findByRole('dialog')).getByText(
        'Nenhuma mensagem foi enviada. O rascunho, com 4 destinatários válidos, deixa de poder ser iniciado.',
      ),
    ).toBeInTheDocument()
  })

  it('sucesso: confirma, avisa do envio em andamento e some com as ações', async () => {
    let current: Record<string, unknown> = { ...CAMPAIGN, counts: { queued: 2, sending: 1 } }
    stubApi({
      campaign: () => current,
      action: () => {
        current = { ...current, status: 'cancelled', counts: { cancelled: 2, sending: 1 } }
        return json(current)
      },
    })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Cancelar' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Cancelar campanha' }))

    expect(
      await screen.findByText('Campanha cancelada. 1 envio em andamento ainda pode terminar aceito.'),
    ).toBeInTheDocument()
    await waitFor(() => expect(actionButtons()).toEqual([]))
  })

  it('409 ao cancelar campanha já concluída', async () => {
    let current: Record<string, unknown> = CAMPAIGN
    stubApi({
      campaign: () => current,
      action: () => {
        current = { ...CAMPAIGN, status: 'completed' }
        return json({ error: { code: 'invalid_transition', message: 'Transição inválida.' } }, 409)
      },
    })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Cancelar' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Cancelar campanha' }))

    expect(await screen.findByText(/A campanha mudou de estado e a ação não foi aplicada: Transição inválida\./)).toBeInTheDocument()
    await waitFor(() => expect(actionButtons()).toEqual([]))
  })
})

describe('configuração de envio', () => {
  const card = async () =>
    within((await screen.findByRole('heading', { name: 'Configuração de envio' })).closest('section') as HTMLElement)
  const field = (scope: ReturnType<typeof within>, label: string) =>
    scope.getByText(label, { selector: 'dt' }).parentElement as HTMLElement

  it('iniciada: valores em modo leitura e bloqueio explicado, sem botão de edição', async () => {
    stubApi({
      user: { ...USER, role: 'operator' },
      campaign: () => ({ ...CAMPAIGN, button_outcomes: { '2': 'opt_out', '0': 'interest' } }),
    })
    renderPage()

    const config = await card()
    expect(
      config.getByText(/^Bloqueada desde a aprovação em 30\/10\/2026, 11:31: público, horário, orçamento e desfechos não mudam/),
    ).toBeInTheDocument()
    expect(field(config, 'Ritmo de envio')).toHaveTextContent('2 msgs/s')
    expect(field(config, 'Horário permitido (diário)')).toHaveTextContent('09:00 às 20:00')
    expect(field(config, 'Início')).toHaveTextContent('Imediato, em 30/10/2026, 11:31')
    expect(within(field(config, 'Desfechos dos botões')).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      'Botão 1: Interesse',
      'Botão 3: Opt-out',
    ])
    expect(config.queryByRole('button')).not.toBeInTheDocument()
    expect(config.queryByRole('link')).not.toBeInTheDocument()
  })

  it.each([
    ['completed', 'Campanha encerrada: a configuração fica só para consulta.'],
    ['cancelled', 'Campanha encerrada: a configuração fica só para consulta.'],
    ['archived', 'Status não reconhecido: a configuração fica só para consulta.'],
  ])('%s fica só para consulta', async (status, text) => {
    stubApi({ campaign: () => ({ ...CAMPAIGN, status }) })
    renderPage()

    expect((await card()).getByText(text)).toBeInTheDocument()
  })

  it('agendada mostra o início agendado como envio único', async () => {
    stubApi({ campaign: () => ({ ...CAMPAIGN, status: 'scheduled', started_at: null, scheduled_at: '2099-01-02T12:00:00Z' }) })
    renderPage()

    const config = await card()
    expect(field(config, 'Início agendado')).toHaveTextContent('02/01/2099, 09:00')
    expect(field(config, 'Início agendado')).toHaveTextContent('Envio único: a campanha não se repete.')
  })

  it('orçamento separa teto, estimativa e custo real', async () => {
    stubApi({
      campaign: () => ({ ...CAMPAIGN, wa_provider: 'd360', budget_cap_usd: '50.00', estimated_cost_usd: '12.345600' }),
      health: { status: 'ok', provider: 'd360', sandbox: true },
    })
    renderPage()

    const config = await card()
    expect(field(config, 'Teto configurado')).toHaveTextContent('US$ 50,00')
    expect(field(config, 'Teto configurado')).toHaveTextContent('Se for atingido, o sistema pausa a campanha.')
    expect(field(config, 'Custo estimado ao iniciar')).toHaveTextContent('US$ 12,3456')
    expect(field(config, 'Custo estimado ao iniciar')).toHaveTextContent('Não é valor cobrado.')
    expect(field(config, 'Custo real')).toHaveTextContent(/Ainda não exibido/)
    expect(field(config, 'Custo real')).not.toHaveTextContent(/US\$/)
  })

  it('sem teto e mock: diz que não há cobrança', async () => {
    stubApi()
    renderPage()

    const config = await card()
    expect(field(config, 'Teto configurado')).toHaveTextContent('Sem teto')
    expect(field(config, 'Custo estimado ao iniciar')).toHaveTextContent('Não registrado')
    expect(field(config, 'Custo real')).toHaveTextContent('Simulação: não há cobrança.')
    expect(field(config, 'Desfechos dos botões')).toHaveTextContent('Nenhum definido')
  })

  it('rascunho fora da sessão do assistente não promete edição', async () => {
    sessionStorage.clear()
    stubApi({ campaign: () => ({ ...CAMPAIGN, status: 'draft', started_at: null, approved_by: null, counts: { draft: 2 } }) })
    renderPage()

    const config = await card()
    expect(config.getByText(/^Rascunho: a configuração ainda pode mudar/)).toBeInTheDocument()
    expect(config.getByText(/só continua o rascunho aberto nesta sessão do navegador/)).toBeInTheDocument()
    expect(config.queryByRole('link')).not.toBeInTheDocument()
    expect(field(config, 'Início')).toHaveTextContent('Definido ao iniciar')
    expect(field(config, 'Custo estimado ao iniciar')).toHaveTextContent('Calculado na revisão, antes de iniciar')
  })

  it('rascunho aberto nesta sessão leva ao assistente', async () => {
    saveWizard(USER.id, { ...initialWizardState(), campaignId: 7 })
    stubApi({ campaign: () => ({ ...CAMPAIGN, status: 'draft', started_at: null, counts: { draft: 2 } }) })
    renderPage()

    const config = await card()
    expect(config.getByRole('link', { name: 'Continuar no assistente' })).toHaveAttribute('href', '/campanhas/nova')
    sessionStorage.clear()
  })

  it('operador não recebe atalho de edição do rascunho', async () => {
    saveWizard(USER.id, { ...initialWizardState(), campaignId: 7 })
    stubApi({ user: { ...USER, role: 'operator' }, campaign: () => ({ ...CAMPAIGN, status: 'draft', counts: { draft: 2 } }) })
    renderPage()

    const config = await card()
    expect(config.getByText('Seu perfil não edita campanhas.')).toBeInTheDocument()
    expect(config.queryByRole('link')).not.toBeInTheDocument()
    sessionStorage.clear()
  })
})

describe('carregamento e erro', () => {
  it('mostra carregando antes da resposta', async () => {
    setToken('valido')
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>(async (input) =>
        new URL(String(input)).pathname === '/auth/me' ? json(USER) : new Promise<Response>(() => {}),
      ),
    )
    renderPage()

    expect(await screen.findByText('Carregando…')).toBeInTheDocument()
    expect(screen.queryByText('Configuração de envio')).not.toBeInTheDocument()
  })

  it('erro de rede mostra o erro com nova tentativa', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>(async (input) => {
        if (new URL(String(input)).pathname === '/auth/me') return json(USER)
        throw new TypeError('Failed to fetch')
      }),
    )
    renderPage()

    expect(await screen.findByText('Não foi possível conectar à API.', {}, { timeout: 8000 })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Tentar de novo' })).toBeInTheDocument()
    expect(actionButtons()).toEqual([])
  }, 10_000)
})
