import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { focusManager } from '@tanstack/react-query'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'

import { Providers } from '@/app/Providers'
import { AppRoutes } from '@/app/routes'
import { setToken } from '@/auth/tokenStore'
import { formatUSD } from '@/lib/format'

import { RecipientPreview } from './review/RecipientPreview'
import { initialWizardState, STALE_UPLOAD } from './wizardReducer'
import { clearWizard, loadWizard, saveWizard } from './wizardStorage'

const USER = {
  id: 1,
  email: 'ana@exemplo.com',
  name: 'Ana',
  role: 'analyst',
  is_active: true,
  created_at: '2026-10-30T00:00:00Z',
}

const CAMPAIGN = {
  id: 7,
  name: 'Bodytech',
  description: null,
  status: 'draft',
  counts: {},
  recipients_version: 2,
  config_version: 0,
  rate_per_second: null,
  send_window_start: null,
  send_window_end: null,
  budget_cap_usd: null,
  button_outcomes: {},
}
const FILE_CAMPAIGN = { ...CAMPAIGN, wa_provider: 'mock' }
const ESTIMATE = {
  valid: 2,
  by_category: {
    MARKETING: {
      count: 2,
      endpoint: 'messages',
      unit_price_usd: '0.0625',
      cost_usd_expected: '0.11',
      cost_usd_max: '0.13',
    },
  },
  expected_delivered: 2,
  cost_usd_expected: '0.11',
  cost_usd_max: '0.13',
  cost_brl_expected: '0.61',
  surcharge_note: null,
  messaging_limit: { limit: 250, used_last_24h: 10, available_now: 240, days_needed: 1 },
  budget_cap_usd: null,
  budget_ok: true,
}
const HEALTH = { status: 'ok', env: 'development', provider: 'mock', sandbox: true, db: 'ok' }

const CSV = [
  'telefone;nome;opt_in;var1',
  '5521987654101;Ana;sim;Ana',
  '5521987654102;Bia;não;Bia',
  '5521987654103;Caio;;Caio',
  '5521987654104;Davi;talvez;Davi',
].join('\n')

const TEMPLATE = {
  id: 3,
  provider: 'mock',
  name: 'oferta_produto',
  language: 'pt_BR',
  category: 'MARKETING',
  status: 'APPROVED',
  parameter_format: 'POSITIONAL',
  body_text: 'Oi {{1}}',
  header_type: 'NONE',
  header_param_count: 0,
  body_param_count: 1,
  body_param_names: [],
  buttons: [
    { index: 0, type: 'QUICK_REPLY', text: 'Tenho interesse' },
    { index: 1, type: 'QUICK_REPLY', text: 'Parar promoções' },
  ],
}

function deferred<T>() {
  let resolve: (value: T) => void = () => undefined
  const promise = new Promise<T>((settle) => {
    resolve = settle
  })
  return { promise, resolve }
}

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status })
}

function stubApi({ user = USER, campaign = CAMPAIGN } = {}) {
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const { pathname } = new URL(String(input))
    if (pathname === '/auth/me') return json(user)
    if (pathname === '/health') return json(HEALTH)
    if (pathname === '/campaigns/7/cancel' && init?.method === 'POST') {
      return json({ ...campaign, status: 'cancelled' })
    }
    if (pathname === '/campaigns/7') return json(campaign)
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const writes = (fetchMock: ReturnType<typeof stubApi>) =>
  fetchMock.mock.calls.filter(([, init]) => init?.method !== 'GET')

function Path() {
  return <output data-testid="path">{useLocation().pathname}</output>
}

function renderPage() {
  setToken('valido')
  return render(
    <Providers>
      <MemoryRouter initialEntries={['/campanhas/nova']}>
        <AppRoutes />
        <Path />
      </MemoryRouter>
    </Providers>,
  )
}

const UPLOAD = {
  total: 4,
  valid: 2,
  skipped: 2,
  removed: 3,
  recipients_version: 2,
  by_reason: { NO_OPT_IN: 2, SUPPRESSED: 1, PARAM_SANITIZED: 1 },
  sample_invalid: [
    {
      row: 3,
      phone: '5521987654101',
      errors: [
        { code: 'NO_OPT_IN', message: "opt-in inválido: '5521987654101'.", level: 'error' },
        { code: 'SUPPRESSED', message: 'Número na lista de supressão.', level: 'error' },
      ],
    },
    {
      row: 4,
      phone: '5521987654102',
      errors: [{ code: 'NO_OPT_IN', message: 'Sem opt-in.', level: 'error' }],
    },
  ],
}

function recipientPreview(index: number) {
  return {
    recipient_id: index + 1,
    status: 'draft',
    template_id: 3,
    template_name: 'oferta_produto',
    language: 'pt_BR',
    preview: { header: null, body: `Mensagem ${index}`, footer: null, buttons: ['Quero'] },
    contact: { id: index, name: `Contato ${index}`, phone_e164: '5521987654101', attributes: {} },
    validation_errors: [
      { code: 'PARAM_SANITIZED', message: 'Parâmetro ajustado.', level: 'warning' },
    ],
  }
}

/** O RecipientPreview sozinho, para trocar o total como faz uma nova validação. */
function Harness({ total }: { total: number }) {
  setToken('valido')
  return (
    <Providers>
      <RecipientPreview campaignId={7} total={total} />
    </Providers>
  )
}

const PROTECTED_FIELDS = [
  'rate_per_second',
  'send_window_start',
  'send_window_end',
  'budget_cap_usd',
  'button_outcomes',
]

/** O mesmo contrato do PATCH real: pré-condição antes de gravar, e só mudança efetiva sobe a versão. */
function patchCampaign(store: { current: Record<string, unknown> }, body: Record<string, unknown>) {
  const { expected_config_version: expected, ...changes } = body
  const touched = PROTECTED_FIELDS.filter((field) => field in changes)
  if (touched.length > 0 && expected === undefined) return json({ error: { code: 'validation_error' } }, 422)
  if (touched.length > 0 && expected !== store.current.config_version) {
    return json({ error: { code: 'campaign_config_changed', message: 'A configuração mudou.' } }, 409)
  }
  const effective = touched.some(
    (field) => JSON.stringify(changes[field]) !== JSON.stringify(store.current[field]),
  )
  store.current = {
    ...store.current,
    ...changes,
    config_version: Number(store.current.config_version) + (effective ? 1 : 0),
  }
  return json(store.current)
}

const refusal = (code: string, status = 409) => json({ error: { code, message: `Recusa: ${code}.` } }, status)

/** As mesmas verificações do start real, na mesma ordem. */
function startCampaign(store: { current: Record<string, unknown> }, body: Record<string, unknown>) {
  const { current } = store
  if (current.status !== 'draft') return refusal('campaign_not_draft')
  if (body.expected_recipients_version !== current.recipients_version) return refusal('recipients_changed')
  if (body.expected_config_version !== current.config_version) return refusal('campaign_config_changed')
  const scheduledAt = (body.scheduled_at as string | undefined) ?? null
  store.current = { ...current, status: scheduledAt ? 'scheduled' : 'running', scheduled_at: scheduledAt }
  return json(store.current)
}

function stubCampaignFlow(
  createResponse: () => Response = () => json(FILE_CAMPAIGN, 201),
  {
    upload = (): Response | Promise<Response> => json(UPLOAD),
    preview = (index: number) => json(recipientPreview(index)),
    valid = 2,
    store = { current: { ...FILE_CAMPAIGN } as Record<string, unknown> },
    estimate = (): Response | Promise<Response> => json(ESTIMATE),
    start = (body: Record<string, unknown>): Response | Promise<Response> =>
      startCampaign(store, body),
  } = {},
) {
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const { pathname } = new URL(String(input))
    if (pathname === '/auth/me') return json(USER)
    if (pathname === '/health') return json(HEALTH)
    if (pathname === '/campaigns' && init?.method === 'POST') {
      // Como a API: a campanha criada traz o que foi pedido.
      const created = createResponse()
      if (created.status !== 201) return created
      return json({ ...(await created.json()), ...JSON.parse(String(init.body)) }, 201)
    }
    if (pathname === '/campaigns/7/cancel') return json({ ...FILE_CAMPAIGN, status: 'cancelled' })
    if (pathname === '/campaigns/7/recipients') {
      return init?.method === 'POST' ? upload() : json({ items: [], total: 0, page: 1, page_size: 50 })
    }
    if (pathname === '/campaigns/7/failures') return json([])
    if (pathname === '/campaigns/7/recipients/export.csv') return new Response('linha;motivo\n')
    if (pathname === '/campaigns/7/preview') {
      return preview(Number(new URL(String(input)).searchParams.get('index')))
    }
    if (pathname === '/campaigns/7/estimate') return estimate()
    if (pathname === '/campaigns/7/start') {
      return start(JSON.parse(String(init?.body)) as Record<string, unknown>)
    }
    if (pathname === '/campaigns/7' && init?.method === 'PATCH') {
      return patchCampaign(store, JSON.parse(String(init.body)) as Record<string, unknown>)
    }
    if (pathname === '/campaigns/7') return json({ ...store.current, counts: { draft: valid } })
    if (pathname === '/templates') return json([TEMPLATE])
    if (pathname === '/templates/3') return json({ ...TEMPLATE, issues: [] })
    if (pathname === '/templates/3/preview') {
      const { params } = JSON.parse(String(init?.body)) as { params: string[] }
      return json({
        preview: { header: null, body: `Oi ${params[0]}`, footer: null, buttons: [] },
        errors: [],
      })
    }
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

async function chooseOption(
  user: ReturnType<typeof userEvent.setup>,
  combobox: string | RegExp,
  option: string,
) {
  await user.click(await screen.findByRole('combobox', { name: combobox }))
  await user.click(await screen.findByRole('option', { name: option }))
}

async function fillFirstStep(user: ReturnType<typeof userEvent.setup>) {
  await screen.findByRole('heading', { name: 'Nova campanha' })
  await user.upload(
    screen.getByLabelText('Arquivo CSV'),
    new File([CSV], 'Bodytech maio.csv', { type: 'text/csv' }),
  )
  await screen.findByText(/4 linhas no total/)
}

const posts = (fetchMock: ReturnType<typeof stubApi>, path: string) =>
  fetchMock.mock.calls.filter(
    ([input, init]) => init?.method === 'POST' && new URL(String(input)).pathname === path,
  )

// Desmonta antes: a página ainda montada gravaria de novo o que chegasse depois da limpeza.
afterEach(() => {
  cleanup()
  clearWizard()
})

describe('NewCampaignPage', () => {
  it('abre na Tela 1 com as etapas seguintes bloqueadas', async () => {
    stubApi()
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Nova campanha' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Campanha e arquivo' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Campanha e arquivo/ })).toHaveAttribute(
      'aria-current',
      'step',
    )
    expect(screen.getByRole('button', { name: /Mapeamento e validação/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: /Revisão e disparo/ })).toBeDisabled()
  })

  it.each(['operator'])('bloqueia %s', async (role) => {
    stubApi({ user: { ...USER, role } })
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Acesso negado' })).toBeInTheDocument()
  })

  it('admin acessa', async () => {
    stubApi({ user: { ...USER, role: 'admin' } })
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Nova campanha' })).toBeInTheDocument()
  })

  describe('retomada de rascunho', () => {
    const DETAILS = { ...initialWizardState().details, name: 'Bodytech', ratePerSecond: '5' }
    const MAPPING = {
      ...initialWizardState().mapping,
      phone: 'telefone',
      name: 'nome',
      optIn: 'opt_in',
      template: { mode: 'fixed' as const, templateId: 3 },
    }

    function saveDraft() {
      saveWizard(USER.id, {
        ...initialWizardState(),
        campaignId: 7,
        details: DETAILS,
        savedDetails: DETAILS,
        savedOutcomes: {},
        baseConfigVersion: 0,
        mapping: MAPPING,
      })
    }

    const choice = () => screen.findByRole('heading', { name: /campanha em rascunho: "Bodytech" \(#7\)/ })
    const resume = () => screen.getByRole('button', { name: 'Retomar campanha' })
    const startNew = () => screen.getByRole('button', { name: 'Criar nova campanha' })
    const confirmNew = () => screen.findByRole('button', { name: 'Cancelar rascunho e criar nova' })

    it('mostra só a escolha: sem formulário, sem etapas e sem ação concorrente', async () => {
      saveDraft()
      const fetchMock = stubCampaignFlow()
      renderPage()

      await choice()

      expect(resume()).toBeInTheDocument()
      expect(startNew()).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Continuar' })).not.toBeInTheDocument()
      expect(screen.queryByLabelText('Nome')).not.toBeInTheDocument()
      expect(screen.queryByLabelText('Arquivo CSV')).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /Campanha e arquivo/ })).not.toBeInTheDocument()
      expect(screen.getByText(/O arquivo CSV não fica salvo/)).toBeInTheDocument()
      expect(screen.getByText(/O rascunho atual é cancelado/)).toBeInTheDocument()
      expect(writes(fetchMock)).toEqual([])
    })

    it('enquanto carrega, também não abre o formulário', async () => {
      saveDraft()
      stubCampaignFlow()
      renderPage()

      await screen.findByRole('heading', { name: 'Nova campanha' })

      expect(screen.queryByLabelText('Nome')).not.toBeInTheDocument()
      await choice()
    })

    it('retomar preserva dados e mapeamento, pede o CSV e nunca faz POST', async () => {
      saveDraft()
      const fetchMock = stubCampaignFlow(undefined, {
        store: { current: { ...FILE_CAMPAIGN, rate_per_second: '5.00' } },
      })
      const user = userEvent.setup()
      renderPage()
      await choice()

      await user.click(resume())

      expect(await screen.findByText(/O arquivo não fica salvo/)).toBeInTheDocument()
      expect(screen.getByLabelText('Nome')).toHaveValue('Bodytech')
      expect(screen.getByLabelText('Ritmo (mensagens por segundo)')).toHaveValue('5')
      expect(screen.getByRole('button', { name: /Mapeamento e validação/ })).toBeDisabled()
      expect(screen.getAllByRole('button', { name: 'Continuar' })).toHaveLength(1)

      await user.upload(
        screen.getByLabelText('Arquivo CSV'),
        new File([CSV], 'lista.csv', { type: 'text/csv' }),
      )
      await user.click(await screen.findByRole('button', { name: 'Continuar' }))

      const template = await screen.findByRole('combobox', { name: 'Template da campanha' })
      expect(template).toHaveTextContent('oferta_produto (pt_BR)')
      expect(screen.getByRole('combobox', { name: /^Telefone/ })).toHaveTextContent('telefone')
      expect(posts(fetchMock, '/campaigns')).toEqual([])
    })

    it('funciona só com teclado e leva o foco ao assistente', async () => {
      saveDraft()
      stubCampaignFlow()
      const user = userEvent.setup()
      const { container } = renderPage()
      await choice()

      resume().focus()
      await user.keyboard('{Enter}')

      await screen.findByLabelText('Nome')
      expect(document.activeElement).toBe(container.querySelector('[tabindex="-1"]'))
    })

    it('criar nova campanha exige confirmação; desistir mantém o rascunho', async () => {
      saveDraft()
      const fetchMock = stubCampaignFlow()
      const user = userEvent.setup()
      renderPage()
      await choice()

      await user.click(startNew())

      expect(await confirmNew()).toBeInTheDocument()
      expect(screen.getByRole('dialog')).toHaveTextContent('não poderá ser retomado')
      expect(writes(fetchMock)).toEqual([])

      await user.click(screen.getByRole('button', { name: 'Manter rascunho' }))

      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      expect(resume()).toBeInTheDocument()
      expect(loadWizard(USER.id)?.campaignId).toBe(7)
      expect(writes(fetchMock)).toEqual([])
    })

    it('confirmar cancela o rascunho, limpa o guardado e a nova campanha faz um POST só', async () => {
      saveDraft()
      const fetchMock = stubCampaignFlow()
      const user = userEvent.setup()
      renderPage()
      await choice()

      await user.click(startNew())
      await user.click(await confirmNew())

      expect(await screen.findByLabelText('Nome')).toHaveValue('')
      expect(loadWizard(USER.id)).toBeNull()
      expect(posts(fetchMock, '/campaigns/7/cancel')).toHaveLength(1)
      expect(posts(fetchMock, '/campaigns')).toEqual([])

      await user.upload(
        screen.getByLabelText('Arquivo CSV'),
        new File([CSV], 'Nova.csv', { type: 'text/csv' }),
      )
      await user.dblClick(await screen.findByRole('button', { name: 'Continuar' }))

      await screen.findByRole('region', { name: 'Mapeamento e validação' })
      expect(posts(fetchMock, '/campaigns')).toHaveLength(1)
    })

    it('se o cancelamento falha, o rascunho continua guardado', async () => {
      saveDraft()
      const fetchMock = stubCampaignFlow()
      const implementation = fetchMock.getMockImplementation() as typeof fetch
      fetchMock.mockImplementation(async (input, init) =>
        String(input).endsWith('/cancel')
          ? json({ error: { code: 'x', message: 'Falhou.' } }, 500)
          : implementation(input, init),
      )
      const user = userEvent.setup()
      renderPage()
      await choice()

      await user.click(startNew())
      await user.click(await confirmNew())

      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      expect(resume()).toBeInTheDocument()
      expect(loadWizard(USER.id)?.campaignId).toBe(7)
    })

    it('atualizar a página volta à escolha, com tudo guardado', async () => {
      saveDraft()
      stubCampaignFlow()
      const user = userEvent.setup()
      const { unmount } = renderPage()
      await choice()
      await user.click(resume())
      await user.clear(await screen.findByLabelText('Nome'))
      await user.type(screen.getByLabelText('Nome'), 'Editada')
      await waitFor(() => expect(loadWizard(USER.id)?.details.name).toBe('Editada'))

      unmount()
      renderPage()

      await screen.findByRole('button', { name: 'Retomar campanha' })
      expect(screen.queryByLabelText('Nome')).not.toBeInTheDocument()
      expect(loadWizard(USER.id)?.details.name).toBe('Editada')
      expect(loadWizard(USER.id)?.mapping.phone).toBe('telefone')
    })

    it('sem conseguir ler a campanha, oferece tentar de novo e explica o descarte', async () => {
      saveDraft()
      const fetchMock = stubCampaignFlow()
      const implementation = fetchMock.getMockImplementation() as typeof fetch
      fetchMock.mockImplementation(async (input, init) =>
        new URL(String(input)).pathname === '/campaigns/7'
          ? json({ error: { code: 'not_found', message: 'Campanha não encontrada.' } }, 404)
          : implementation(input, init),
      )
      const user = userEvent.setup()
      renderPage()

      expect(await screen.findByText('Campanha não encontrada.')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Tentar de novo' })).toBeInTheDocument()
      expect(loadWizard(USER.id)?.campaignId).toBe(7)
      expect(screen.queryByLabelText('Nome')).not.toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Descartar e criar nova campanha' }))

      expect(await screen.findByLabelText('Nome')).toHaveValue('')
      expect(loadWizard(USER.id)).toBeNull()
      expect(writes(fetchMock)).toEqual([])
    })
  })

  it('campanha que saiu de rascunho vai para o detalhe e não pode ser retomada', async () => {
    saveWizard(USER.id, { ...initialWizardState(), campaignId: 7 })
    const fetchMock = stubApi({ campaign: { ...CAMPAIGN, status: 'running' } })
    renderPage()

    await waitFor(() => expect(screen.getByTestId('path').textContent).toBe('/campanhas/7'))
    expect(loadWizard(USER.id)).toBeNull()
    expect(writes(fetchMock)).toEqual([])
  })

  describe('Tela 1', () => {
    it('sugere o nome pelo arquivo e o modelo pode ser baixado', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      renderPage()
      await fillFirstStep(user)

      expect(screen.getByLabelText('Nome')).toHaveValue('Bodytech maio')
      expect(screen.getByRole('link', { name: 'Baixar modelo de CSV' })).toHaveAttribute(
        'href',
        '/modelo_campanha.csv',
      )
      expect(screen.getAllByRole('cell', { name: 'Caio' }).length).toBeGreaterThan(0)
    })

    it('não avança sem arquivo nem cria a campanha', async () => {
      const fetchMock = stubCampaignFlow()
      const user = userEvent.setup()
      renderPage()
      await screen.findByRole('heading', { name: 'Nova campanha' })

      await user.type(screen.getByLabelText('Nome'), 'Bodytech')
      await user.click(screen.getByRole('button', { name: 'Continuar' }))

      expect(await screen.findByText('Escolha o arquivo CSV para continuar.')).toBeInTheDocument()
      expect(posts(fetchMock, '/campaigns')).toEqual([])
    })

    it('duplo clique cria uma campanha só', async () => {
      const fetchMock = stubCampaignFlow()
      const user = userEvent.setup()
      renderPage()
      await fillFirstStep(user)

      await user.dblClick(screen.getByRole('button', { name: 'Continuar' }))

      expect(await screen.findByRole('region', { name: 'Mapeamento e validação' })).toBeInTheDocument()
      expect(posts(fetchMock, '/campaigns')).toHaveLength(1)
    })

    it('mostra o erro da API em português e permanece na tela', async () => {
      stubCampaignFlow(() => json({ error: { code: 'validation_error', message: 'Nome de campanha recusado.' } }, 422))
      const user = userEvent.setup()
      renderPage()
      await fillFirstStep(user)

      await user.click(screen.getByRole('button', { name: 'Continuar' }))

      expect(await screen.findByText('Nome de campanha recusado.')).toBeInTheDocument()
      expect(screen.getByRole('region', { name: 'Campanha e arquivo' })).toBeInTheDocument()
    })

    it('falha de rede permite tentar de novo, sem campanha duplicada', async () => {
      let attempts = 0
      const fetchMock = stubCampaignFlow(() => {
        attempts += 1
        if (attempts === 1) throw new TypeError('Failed to fetch')
        return json(FILE_CAMPAIGN, 201)
      })
      const user = userEvent.setup()
      renderPage()
      await fillFirstStep(user)

      await user.click(screen.getByRole('button', { name: 'Continuar' }))
      expect(await screen.findByText('Não foi possível conectar à API.')).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: 'Continuar' }))

      await screen.findByRole('region', { name: 'Mapeamento e validação' })
      expect(posts(fetchMock, '/campaigns')).toHaveLength(2)
    })

    it('voltar e continuar envia PATCH só do que mudou', async () => {
      const fetchMock = stubCampaignFlow()
      const implementation = fetchMock.getMockImplementation() as typeof fetch
      fetchMock.mockImplementation(async (input, init) =>
        init?.method === 'PATCH' ? json(FILE_CAMPAIGN) : implementation(input, init),
      )
      const user = userEvent.setup()
      renderPage()
      await fillFirstStep(user)
      await user.click(screen.getByRole('button', { name: 'Continuar' }))
      await user.click(await screen.findByRole('button', { name: 'Voltar' }))

      await user.clear(await screen.findByLabelText('Nome'))
      await user.type(screen.getByLabelText('Nome'), 'Novo nome')
      await user.click(screen.getByRole('button', { name: 'Continuar' }))

      await screen.findByRole('region', { name: 'Mapeamento e validação' })
      const patches = fetchMock.mock.calls.filter(([, init]) => init?.method === 'PATCH')
      expect(patches).toHaveLength(1)
      expect(JSON.parse(String(patches[0][1]?.body))).toEqual({ name: 'Novo nome' })
      expect(posts(fetchMock, '/campaigns')).toHaveLength(1)
    })

    it('voltar e continuar sem mudar nada não escreve', async () => {
      const fetchMock = stubCampaignFlow()
      const user = userEvent.setup()
      renderPage()
      await fillFirstStep(user)
      await user.click(screen.getByRole('button', { name: 'Continuar' }))
      await user.click(await screen.findByRole('button', { name: 'Voltar' }))

      await user.click(await screen.findByRole('button', { name: 'Continuar' }))

      await screen.findByRole('region', { name: 'Mapeamento e validação' })
      expect(fetchMock.mock.calls.filter(([, init]) => init?.method === 'PATCH')).toEqual([])
    })

    it('avisa as colunas que somem ao trocar o arquivo', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      renderPage()
      await fillFirstStep(user)

      await user.upload(
        screen.getByLabelText('Arquivo CSV'),
        new File(['celular;nome\n1;Ana\n'], 'outro.csv', { type: 'text/csv' }),
      )

      expect(await screen.findByText(/telefone, opt_in\. Revise o mapeamento/)).toBeInTheDocument()
    })
  })

  describe('Tela 2', () => {
    async function openMapping(user: ReturnType<typeof userEvent.setup>) {
      renderPage()
      await fillFirstStep(user)
      await user.click(screen.getByRole('button', { name: 'Continuar' }))
      await screen.findByRole('region', { name: 'Contatos' })
    }

    it('explica como o opt-in do arquivo foi entendido, sem mostrar telefones', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      await openMapping(user)

      const panel = screen.getByRole('region', { name: 'Como o opt-in foi entendido' })
      const group = (label: string) => within(panel).getByText(label).closest('li')
      expect(group('Com opt-in indicado no arquivo')).toHaveTextContent(
        'Com opt-in indicado no arquivo1',
      )
      expect(group('Com negativa indicada no arquivo')).toHaveTextContent('isto não descadastra')
      expect(group('Sem informação no arquivo')).toHaveTextContent('Não concede nem revoga')
      expect(group('Valor desconhecido')).toHaveTextContent('Exemplos: talvez')
      expect(panel).not.toHaveTextContent('Autorizado')
      expect(within(panel).getByText('Exemplos: talvez')).toBeInTheDocument()
      expect(panel).not.toHaveTextContent('5521987654101')
    })

    it('avisa que o painel é estimativa e o que ele não considera', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      await openMapping(user)

      const panel = screen.getByRole('region', { name: 'Como o opt-in foi entendido' })
      expect(within(panel).getByText('Estimativa pelo arquivo, não a decisão final')).toBeInTheDocument()
      for (const limit of [
        'supressões cadastradas',
        'consentimento histórico completo',
        'duplicidades resolvidas pelo backend',
        'outras regras da validação oficial',
      ]) {
        expect(within(panel).getByText(limit)).toBeInTheDocument()
      }
      expect(within(panel).getByText('A decisão definitiva vem da validação da API.')).toBeInTheDocument()
    })

    it('mostra o arquivo carregado e oferece a troca, mantendo a prévia', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      renderPage()
      await fillFirstStep(user)

      expect(screen.getByText('Arquivo carregado')).toBeInTheDocument()
      expect(screen.getAllByText('Bodytech maio.csv')).not.toHaveLength(0)
      expect(screen.queryByText('Escolha ou arraste um arquivo CSV')).not.toBeInTheDocument()
      expect(screen.getByRole('table')).toBeInTheDocument()

      const input = screen.getByLabelText('Arquivo CSV')
      const open = vi.spyOn(input, 'click')
      await user.click(screen.getByRole('button', { name: 'Trocar arquivo' }))
      expect(open).toHaveBeenCalled()

      await user.upload(input, new File(['telefone;nome\n5521987654101;Bia\n'], 'outro.csv'))

      expect(await screen.findByText('outro.csv', { selector: 'p' })).toBeInTheDocument()
      expect(await screen.findByText(/1 linha no total/)).toBeInTheDocument()
    })

    it('Voltar preserva nome e arquivo', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      await openMapping(user)

      await user.click(screen.getByRole('button', { name: 'Voltar' }))

      expect(await screen.findByLabelText('Nome')).toHaveValue('Bodytech maio')
      expect(screen.getByText(/4 linhas no total/)).toBeInTheDocument()
    })

    it('destaca a falta da coluna de opt-in', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      await openMapping(user)

      await chooseOption(user, /^Opt-in/, 'Não importar')

      const panel = screen.getByRole('region', { name: 'Como o opt-in foi entendido' })
      expect(within(panel).getByText('Nenhuma coluna de opt-in escolhida')).toBeInTheDocument()
      expect(within(panel).getByText('Sem informação no arquivo').closest('li')).toHaveTextContent(
        '4',
      )
    })

    it('a prévia acompanha a troca da variável', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      await openMapping(user)
      await chooseOption(user, 'Template da campanha', 'oferta_produto (pt_BR)')

      const preview = await screen.findByRole('region', { name: 'Prévia da mensagem' })
      expect(await within(preview).findByText('Oi Ana')).toBeInTheDocument()

      await chooseOption(user, 'Coluna de {{1}}', 'telefone')

      expect(await within(preview).findByText('Oi 5521987654101')).toBeInTheDocument()
    })

    it('botão de descadastro mantém o selo e avisa ao escolher outro desfecho', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      await openMapping(user)
      await chooseOption(user, 'Template da campanha', 'oferta_produto (pt_BR)')

      const buttons = await screen.findByRole('region', { name: 'Botões' })
      expect(within(buttons).getByText('Descadastro')).toBeInTheDocument()
      const warning = 'Este botão continuará descadastrando o contato; a escolha só altera o funil.'
      expect(screen.queryByText(warning)).not.toBeInTheDocument()

      await chooseOption(user, 'Botão 2: Parar promoções', 'Rejeição')

      expect(await screen.findByText(warning)).toBeInTheDocument()
      expect(within(buttons).getByText('Descadastro')).toBeInTheDocument()
    })

    it('nada é enviado antes de confirmar a validação', async () => {
      const fetchMock = stubCampaignFlow()
      const user = userEvent.setup()
      await openMapping(user)
      await chooseOption(user, 'Template da campanha', 'oferta_produto (pt_BR)')
      await screen.findByRole('region', { name: 'Botões' })

      const paths = fetchMock.mock.calls.map(([input]) => new URL(String(input)).pathname)
      expect(paths).not.toContain('/campaigns/7/recipients')
      expect(fetchMock.mock.calls.filter(([, init]) => init?.method === 'PATCH')).toEqual([])
      expect(screen.getByRole('button', { name: 'Validar destinatários' })).toBeDisabled()
    })
  })

  describe('validação', () => {
    type User = ReturnType<typeof userEvent.setup>
    const validateButton = () => screen.getByRole('button', { name: 'Validar destinatários' })
    const confirmation = () => screen.getByRole('checkbox', { name: /Entendi e quero validar/ })
    const continueButton = () => screen.getByRole('button', { name: 'Continuar para a revisão' })
    const report = () => screen.findByRole('region', { name: 'Resultado da validação' })
    const uploads = (fetchMock: ReturnType<typeof stubApi>) => posts(fetchMock, '/campaigns/7/recipients')

    async function readyToValidate(user: User) {
      renderPage()
      await fillFirstStep(user)
      await user.click(screen.getByRole('button', { name: 'Continuar' }))
      await chooseOption(user, 'Template da campanha', 'oferta_produto (pt_BR)')
      await screen.findByRole('region', { name: 'Botões' })
    }

    async function validate(user: User) {
      await user.click(confirmation())
      await user.click(validateButton())
    }

    it('avisa do cadastro global e exige a confirmação', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      await readyToValidate(user)

      expect(
        screen.getByText(
          'Validar atualiza o cadastro global de contatos, incluindo o consentimento, mesmo que a campanha nunca seja disparada.',
        ),
      ).toBeInTheDocument()
      expect(validateButton()).toBeDisabled()

      await user.click(confirmation())

      expect(validateButton()).toBeEnabled()
    })

    it('salva os desfechos, envia com replace e mostra o resultado da API', async () => {
      const fetchMock = stubCampaignFlow()
      const user = userEvent.setup()
      await readyToValidate(user)

      await validate(user)

      const panel = within(await report())
      const stat = (label: string) => panel.getByText(label).closest('div')
      expect(stat('Linhas no arquivo')).toHaveTextContent('4')
      expect(stat('Prontos para envio')).toHaveTextContent('2')
      expect(stat('Não serão enviados')).toHaveTextContent('2')
      expect(stat('Removidos da lista anterior')).toHaveTextContent('3')
      expect(panel.getByText(/3 linha\(s\) da validação anterior saíram/)).toBeInTheDocument()
      expect(panel.getByText(/a soma passa do total que não será enviado/)).toBeInTheDocument()
      expect(panel.getByRole('heading', { name: /Avisos/ })).toBeInTheDocument()

      const calls = fetchMock.mock.calls.filter(([, init]) => init?.method && init.method !== 'GET')
      const urls = calls.map(([input, init]) => `${init?.method} ${new URL(String(input)).pathname}`)
      expect(urls.slice(-2)).toEqual(['PATCH /campaigns/7', 'POST /campaigns/7/recipients'])
      const body = uploads(fetchMock)[0][1]?.body as FormData
      expect(body.get('replace')).toBe('true')
      expect(confirmation()).not.toBeChecked()
    })

    it('mostra todos os motivos por linha, com telefones mascarados', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      await readyToValidate(user)

      await validate(user)

      const panel = await report()
      const row = within(panel).getByRole('cell', { name: '3' }).closest('tr') as HTMLElement
      expect(within(row).getByText('Sem opt-in')).toBeInTheDocument()
      expect(within(row).getByText('Número na lista de supressão.')).toBeInTheDocument()
      expect(panel).not.toHaveTextContent('5521987654101')
      expect(panel).toHaveTextContent('5521*****4101')
    })

    it('não guarda telefones nem o CSV na sessão', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      await readyToValidate(user)

      await validate(user)
      await report()

      const stored = JSON.stringify(loadWizard(USER.id))
      expect(stored).not.toContain('5521987654101')
      expect(stored).not.toContain('Ana')
    })

    it('cliques repetidos enviam um único arquivo', async () => {
      let finish: (response: Response) => void = () => undefined
      const fetchMock = stubCampaignFlow(undefined, {
        upload: () => new Promise<Response>((resolve) => (finish = resolve)),
      })
      const user = userEvent.setup()
      await readyToValidate(user)
      await user.click(confirmation())

      // No mesmo ciclo do React: o botão ainda não foi desabilitado no segundo clique.
      act(() => {
        validateButton().click()
        validateButton().click()
      })
      await waitFor(() => expect(validateButton()).toBeDisabled())
      await waitFor(() => expect(uploads(fetchMock)).toHaveLength(1))

      finish(json(UPLOAD))
      await report()
      expect(uploads(fetchMock)).toHaveLength(1)
    })

    it('erro recuperável preserva arquivo e mapeamento e permite repetir', async () => {
      let attempts = 0
      const fetchMock = stubCampaignFlow(undefined, {
        upload: () => {
          attempts += 1
          return attempts === 1
            ? json({ error: { code: 'invalid_csv', message: 'CSV ilegível.' } }, 422)
            : json(UPLOAD)
        },
      })
      const user = userEvent.setup()
      await readyToValidate(user)

      await validate(user)

      expect(await screen.findByText('CSV ilegível.')).toBeInTheDocument()
      expect(screen.getByText(/continuam aqui/)).toBeInTheDocument()
      expect(screen.queryByRole('region', { name: 'Resultado da validação' })).not.toBeInTheDocument()
      expect(continueButton()).toBeDisabled()
      expect(screen.getByRole('combobox', { name: 'Template da campanha' })).toHaveTextContent(
        'oferta_produto',
      )
      expect(confirmation()).toBeChecked()

      await user.click(validateButton())

      await report()
      expect(uploads(fetchMock)).toHaveLength(2)
      expect(screen.queryByText('CSV ilegível.')).not.toBeInTheDocument()
    })

    it('queda de conexão no upload preserva os dados e explica', async () => {
      let attempts = 0
      const fetchMock = stubCampaignFlow(undefined, {
        upload: () => {
          attempts += 1
          if (attempts === 1) throw new TypeError('Failed to fetch')
          return json(UPLOAD)
        },
      })
      const user = userEvent.setup()
      await readyToValidate(user)

      await validate(user)

      expect(await screen.findByText('Não foi possível conectar à API.')).toBeInTheDocument()
      await user.click(validateButton())
      await report()
      expect(uploads(fetchMock)).toHaveLength(2)
    })

    it('reenvio após correção troca o relatório e pede nova confirmação', async () => {
      let attempts = 0
      const fetchMock = stubCampaignFlow(undefined, {
        upload: () => {
          attempts += 1
          return json(attempts === 1 ? UPLOAD : { ...UPLOAD, valid: 4, skipped: 0, by_reason: {} })
        },
      })
      const user = userEvent.setup()
      await readyToValidate(user)
      await validate(user)
      await report()

      expect(validateButton()).toBeDisabled()
      await validate(user)

      await waitFor(() => expect(uploads(fetchMock)).toHaveLength(2))
      const panel = within(await report())
      await waitFor(() => expect(panel.getByText('Prontos para envio').closest('div')).toHaveTextContent('4'))
      expect(panel.queryByRole('button', { name: 'Baixar linhas excluídas, com o motivo' })).not.toBeInTheDocument()
      for (const call of uploads(fetchMock)) {
        const body = call[1]?.body as FormData
        expect(body.get('replace')).toBe('true')
      }
    })

    it('Baixar linhas excluídas usa o export da API, com todos os inválidos', async () => {
      const fetchMock = stubCampaignFlow()
      URL.createObjectURL = vi.fn(() => 'blob:x')
      URL.revokeObjectURL = vi.fn()
      const user = userEvent.setup()
      await readyToValidate(user)
      await validate(user)

      await user.click(within(await report()).getByRole('button', { name: 'Baixar linhas excluídas, com o motivo' }))

      await waitFor(() => expect(URL.createObjectURL).toHaveBeenCalled())
      const paths = fetchMock.mock.calls.map(([input]) => new URL(String(input)).pathname)
      expect(paths).toContain('/campaigns/7/recipients/export.csv')
    })

    it('sem ignorados, não oferece download nem amostra', async () => {
      stubCampaignFlow(undefined, {
        upload: () =>
          json({ ...UPLOAD, valid: 4, skipped: 0, by_reason: { PARAM_SANITIZED: 2 }, sample_invalid: [] }),
      })
      const user = userEvent.setup()
      await readyToValidate(user)

      await validate(user)

      const panel = within(await report())
      expect(panel.queryByRole('button', { name: 'Baixar linhas excluídas, com o motivo' })).not.toBeInTheDocument()
      expect(panel.queryByRole('heading', { name: 'Motivos de exclusão' })).not.toBeInTheDocument()
      expect(panel.getByRole('heading', { name: /Avisos/ })).toBeInTheDocument()
    })

    it('campanha já iniciada recusa o upload e leva ao detalhe', async () => {
      stubCampaignFlow(undefined, {
        upload: () =>
          json({ error: { code: 'campaign_not_draft', message: 'Campanha já iniciada.' } }, 409),
      })
      const user = userEvent.setup()
      await readyToValidate(user)

      await validate(user)

      expect(await screen.findByText('Campanha já iniciada.')).toBeInTheDocument()
      expect(screen.getByRole('link', { name: 'Abrir a campanha' })).toHaveAttribute(
        'href',
        '/campanhas/7',
      )
      expect(screen.queryByRole('region', { name: 'Mapeamento e validação' })).not.toBeInTheDocument()
      expect(loadWizard(USER.id)).toBeNull()
    })

    it('zero válidos trava o avanço e explica', async () => {
      stubCampaignFlow(undefined, {
        upload: () => json({ ...UPLOAD, valid: 0, skipped: 4 }),
      })
      const user = userEvent.setup()
      await readyToValidate(user)

      await validate(user)

      await report()
      expect(screen.getByText(/Nenhum destinatário válido/)).toBeInTheDocument()
      expect(continueButton()).toBeDisabled()
    })

    it('mudar o mapeamento desatualiza o relatório', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      await readyToValidate(user)
      await validate(user)
      await report()
      expect(continueButton()).toBeEnabled()

      await chooseOption(user, 'Coluna de {{1}}', 'telefone')

      expect(await screen.findByText('Relatório desatualizado')).toBeInTheDocument()
      expect(continueButton()).toBeDisabled()
    })

    it('voltar à Tela 2 mantém o relatório', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      await readyToValidate(user)
      await validate(user)
      await report()

      await user.click(screen.getByRole('button', { name: 'Voltar' }))
      await user.click(await screen.findByRole('button', { name: 'Continuar' }))

      await report()
      expect(continueButton()).toBeEnabled()
    })

    describe('UX-01A.1: feedback da validação', () => {
      const validationPanel = () => within(screen.getByRole('region', { name: 'Validação' }))
      const status = () => validationPanel().getByRole('status')
      const navLink = (name: string) =>
        within(screen.getByRole('navigation', { name: 'Seções desta etapa' })).getByRole('link', { name })

      function deferred() {
        const pending: ((response: Response) => void)[] = []
        return { pending, upload: () => new Promise<Response>((resolve) => pending.push(resolve)) }
      }

      it('durante a requisição avisa que está validando e impede outro clique', async () => {
        const { pending, upload } = deferred()
        const fetchMock = stubCampaignFlow(undefined, { upload })
        const user = userEvent.setup()
        await readyToValidate(user)

        await validate(user)

        expect(await within(status()).findByText('Validando destinatários...')).toBeInTheDocument()
        expect(validateButton()).toBeDisabled()
        expect(navLink('Validar, pendente')).toBeInTheDocument()
        await user.click(validateButton())
        expect(uploads(fetchMock)).toHaveLength(1)

        pending[0](json(UPLOAD))
        expect(await within(status()).findByText('Validação concluída')).toBeInTheDocument()
        expect(status()).not.toHaveTextContent('Validando destinatários...')
      })

      it('sucesso com elegíveis e excluídos mostra os totais junto do botão e o próximo passo', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        await readyToValidate(user)

        await validate(user)

        const region = within(status())
        expect(await region.findByText('Validação concluída')).toBeInTheDocument()
        expect(region.getByText('A API conferiu 4 linhas do arquivo.')).toBeInTheDocument()
        expect(region.getByText('Elegíveis para envio:').parentElement).toHaveTextContent('2')
        expect(region.getByText('Excluídos pelas regras:').parentElement).toHaveTextContent('2')
        expect(navLink('Validar, concluída')).toBeInTheDocument()

        await user.click(region.getByRole('button', { name: 'Ir para a revisão' }))
        expect(await screen.findByRole('region', { name: 'Configuração de envio' })).toBeInTheDocument()
      })

      it('sucesso com todos elegíveis mostra zero excluídos', async () => {
        stubCampaignFlow(undefined, {
          upload: () => json({ ...UPLOAD, valid: 4, skipped: 0, by_reason: {}, sample_invalid: [] }),
        })
        const user = userEvent.setup()
        await readyToValidate(user)

        await validate(user)

        const region = within(status())
        expect(await region.findByText('Validação concluída')).toBeInTheDocument()
        expect(region.getByText('Elegíveis para envio:').parentElement).toHaveTextContent('4')
        expect(region.getByText('Excluídos pelas regras:').parentElement).toHaveTextContent('0')
        expect(region.getByRole('button', { name: 'Ir para a revisão' })).toBeEnabled()
      })

      it('sucesso com zero elegíveis distingue a validação concluída do bloqueio do avanço', async () => {
        stubCampaignFlow(undefined, { upload: () => json({ ...UPLOAD, valid: 0, skipped: 4 }) })
        const user = userEvent.setup()
        await readyToValidate(user)

        await validate(user)

        const region = within(status())
        expect(await region.findByText('Validação concluída, sem contatos elegíveis')).toBeInTheDocument()
        expect(region.getByText('Elegíveis para envio:').parentElement).toHaveTextContent('0')
        expect(region.getByText('Excluídos pelas regras:').parentElement).toHaveTextContent('4')
        expect(region.queryByRole('button', { name: 'Ir para a revisão' })).not.toBeInTheDocument()
        expect(navLink('Validar, pendente')).toBeInTheDocument()
        expect(continueButton()).toBeDisabled()
      })

      it('erro HTTP mostra a mensagem, não mostra sucesso e permite nova tentativa', async () => {
        let attempts = 0
        stubCampaignFlow(undefined, {
          upload: () => {
            attempts += 1
            return attempts === 1
              ? json({ error: { code: 'invalid_csv', message: 'CSV ilegível.' } }, 422)
              : json(UPLOAD)
          },
        })
        const user = userEvent.setup()
        await readyToValidate(user)

        await validate(user)

        expect(await validationPanel().findByText('CSV ilegível.')).toBeInTheDocument()
        expect(screen.getByText('CSV ilegível.').closest('[role="alert"]')).toHaveTextContent(
          'Não foi possível validar',
        )
        expect(status()).toBeEmptyDOMElement()
        expect(navLink('Validar, pendente')).toBeInTheDocument()

        await user.click(validateButton())
        expect(await within(status()).findByText('Validação concluída')).toBeInTheDocument()
        expect(screen.queryByText('CSV ilegível.')).not.toBeInTheDocument()
      })

      it('falha de rede mostra a mensagem e não mostra sucesso', async () => {
        stubCampaignFlow(undefined, {
          upload: () => {
            throw new TypeError('Failed to fetch')
          },
        })
        const user = userEvent.setup()
        await readyToValidate(user)

        await validate(user)

        expect(await validationPanel().findByText('Não foi possível conectar à API.')).toBeInTheDocument()
        expect(status()).not.toHaveTextContent('Validação concluída')
        expect(validateButton()).toBeEnabled()
      })

      it('falha numa nova tentativa mantém o relatório anterior sem apresentá-lo como novo', async () => {
        let attempts = 0
        stubCampaignFlow(undefined, {
          upload: () => {
            attempts += 1
            return attempts === 1 ? json(UPLOAD) : json({ error: { code: 'x', message: 'Erro interno.' } }, 500)
          },
        })
        const user = userEvent.setup()
        await readyToValidate(user)
        await validate(user)
        await within(status()).findByText('Validação concluída')

        await validate(user)

        expect(await validationPanel().findByText('Erro interno.')).toBeInTheDocument()
        expect(
          validationPanel().getByText(/Esta tentativa não trouxe resultado novo\. O relatório abaixo é o da validação anterior, só para consulta/),
        ).toBeInTheDocument()
        expect(status()).not.toHaveTextContent('Validação concluída')
        const previous = within(await report())
        expect(previous.getByText('Validação anterior, só para consulta')).toBeInTheDocument()
        expect(previous.queryByText('Relatório desatualizado')).not.toBeInTheDocument()
        expect(previous.getByText('Prontos para envio').closest('div')).toHaveTextContent('2')
      })

      it('revalidar não mantém o check de concluída enquanto a API não responde', async () => {
        let attempts = 0
        const later: ((response: Response) => void)[] = []
        stubCampaignFlow(undefined, {
          upload: () => {
            attempts += 1
            return attempts === 1 ? json(UPLOAD) : new Promise<Response>((resolve) => later.push(resolve))
          },
        })
        const user = userEvent.setup()
        await readyToValidate(user)
        await validate(user)
        await within(status()).findByText('Validação concluída')
        expect(navLink('Validar, concluída')).toBeInTheDocument()

        await validate(user)

        expect(await within(status()).findByText('Validando destinatários...')).toBeInTheDocument()
        expect(navLink('Validar, pendente')).toBeInTheDocument()
        expect(continueButton()).toBeDisabled()
        later[0](json(UPLOAD))
        await within(status()).findByText('Validação concluída')
      })

      it('mudar a configuração depois de validar pede nova validação e tira o sucesso', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        await readyToValidate(user)
        await validate(user)
        await within(status()).findByText('Validação concluída')

        await chooseOption(user, 'Coluna de {{1}}', 'telefone')

        expect(await within(status()).findByText(/Algo mudou depois da última validação/)).toBeInTheDocument()
        expect(status()).not.toHaveTextContent('Validação concluída')
        expect(within(status()).queryByRole('button', { name: 'Ir para a revisão' })).not.toBeInTheDocument()
        expect(navLink('Validar, pendente')).toBeInTheDocument()
        expect(continueButton()).toBeDisabled()
      })

      it('mensagens acessíveis: região de status única, botão descrito por ela e atalho ao relatório', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        await readyToValidate(user)

        expect(status()).toHaveAttribute('aria-atomic', 'true')
        expect(status()).toBeEmptyDOMElement()
        expect(validateButton()).toHaveAttribute('aria-describedby', status().id)

        await validate(user)
        await within(status()).findByText('Validação concluída')
        expect(validationPanel().getAllByRole('status')).toHaveLength(1)

        await user.click(within(status()).getByRole('button', { name: 'Ver relatório detalhado' }))
        expect((await report()).parentElement).toHaveFocus()
      })
    })

    describe('UX-01A.2: bloqueio após revalidação malsucedida', () => {
      const validationPanel = () => within(screen.getByRole('region', { name: 'Validação' }))
      const status = () => validationPanel().getByRole('status')
      const navLink = (name: string) =>
        within(screen.getByRole('navigation', { name: 'Seções desta etapa' })).getByRole('link', { name })
      const reviewStepButton = () =>
        within(screen.getByRole('navigation', { name: 'Etapas da campanha' })).getByRole('button', {
          name: /Revisão e disparo/,
        })
      const BLOCKED = 'A última validação falhou. Valide de novo para continuar.'

      /** Primeira validação aceita; as seguintes seguem `next`. */
      function successThen(next: () => Response) {
        let attempts = 0
        return stubCampaignFlow(undefined, {
          upload: () => {
            attempts += 1
            return attempts === 1 ? json(UPLOAD) : next()
          },
        })
      }

      async function validateThenFail(user: User) {
        await readyToValidate(user)
        await validate(user)
        await within(status()).findByText('Validação concluída')
        expect(continueButton()).toBeEnabled()
        await validate(user)
        await validationPanel().findByText('Erro interno.')
      }

      const serverError = () => json({ error: { code: 'internal', message: 'Erro interno.' } }, 500)

      it('sucesso e depois falha: botão, stepper e indicador bloqueiam a revisão', async () => {
        successThen(serverError)
        const user = userEvent.setup()
        await validateThenFail(user)

        expect(continueButton()).toBeDisabled()
        expect(screen.getByText(BLOCKED)).toBeInTheDocument()
        expect(reviewStepButton()).toBeDisabled()
        expect(navLink('Validar, pendente')).toBeInTheDocument()
        expect(validationPanel().queryByRole('button', { name: 'Ir para a revisão' })).not.toBeInTheDocument()

        await user.click(reviewStepButton())
        expect(screen.queryByRole('region', { name: 'Configuração de envio' })).not.toBeInTheDocument()
        expect(screen.getByRole('region', { name: 'Mapeamento e validação' })).toBeInTheDocument()
      })

      it('o relatório anterior fica só para consulta, sem passar por atual', async () => {
        successThen(serverError)
        const user = userEvent.setup()
        await validateThenFail(user)

        const previous = within(await report())
        expect(previous.getByText('Validação anterior, só para consulta')).toBeInTheDocument()
        expect(previous.getByText(/não liberam a revisão/)).toBeInTheDocument()
        expect(previous.queryByText('Relatório desatualizado')).not.toBeInTheDocument()
        expect(previous.getByText('Prontos para envio').closest('div')).toHaveTextContent('2')
        expect(status()).not.toHaveTextContent('Validação concluída')
      })

      it('falha de rede depois do sucesso também bloqueia', async () => {
        successThen(() => {
          throw new TypeError('Failed to fetch')
        })
        const user = userEvent.setup()
        await readyToValidate(user)
        await validate(user)
        await within(status()).findByText('Validação concluída')

        await validate(user)

        expect(await validationPanel().findByText('Não foi possível conectar à API.')).toBeInTheDocument()
        expect(continueButton()).toBeDisabled()
        expect(reviewStepButton()).toBeDisabled()
      })

      it('falha e depois sucesso: a revisão volta a abrir', async () => {
        let attempts = 0
        stubCampaignFlow(undefined, {
          upload: () => {
            attempts += 1
            return attempts === 2 ? serverError() : json(UPLOAD)
          },
        })
        const user = userEvent.setup()
        await validateThenFail(user)
        // A confirmação continua marcada depois de uma falha: basta repetir.
        expect(confirmation()).toBeChecked()

        await user.click(validateButton())

        expect(await within(status()).findByText('Validação concluída')).toBeInTheDocument()
        expect(continueButton()).toBeEnabled()
        expect(reviewStepButton()).toBeEnabled()
        expect(navLink('Validar, concluída')).toBeInTheDocument()
        expect(screen.queryByText('Validação anterior, só para consulta')).not.toBeInTheDocument()
        expect(screen.queryByText(BLOCKED)).not.toBeInTheDocument()
        await user.click(continueButton())
        expect(await screen.findByRole('region', { name: 'Configuração de envio' })).toBeInTheDocument()
      })

      it('recarregar e retomar mantém o bloqueio e pede o arquivo de novo', async () => {
        successThen(serverError)
        const user = userEvent.setup()
        const { unmount } = renderPage()
        await fillFirstStep(user)
        await user.click(screen.getByRole('button', { name: 'Continuar' }))
        await chooseOption(user, 'Template da campanha', 'oferta_produto (pt_BR)')
        await screen.findByRole('region', { name: 'Botões' })
        await validate(user)
        await within(status()).findByText('Validação concluída')
        await validate(user)
        await validationPanel().findByText('Erro interno.')
        expect(loadWizard(USER.id)?.lastUpload).toMatchObject({ retryFailed: true, signature: STALE_UPLOAD })

        unmount()
        renderPage()
        await user.click(await screen.findByRole('button', { name: 'Retomar campanha' }))

        expect(await screen.findByRole('region', { name: 'Campanha e arquivo' })).toBeInTheDocument()
        expect(screen.queryByRole('region', { name: 'Configuração de envio' })).not.toBeInTheDocument()
        expect(screen.getByText(/A última validação não terminou com sucesso: depois de escolher o arquivo/)).toBeInTheDocument()
        expect(reviewStepButton()).toBeDisabled()

        await user.upload(
          screen.getByLabelText('Arquivo CSV'),
          new File([CSV], 'Bodytech maio.csv', { type: 'text/csv' }),
        )
        await screen.findByText(/4 linhas no total/)
        await user.click(screen.getByRole('button', { name: 'Continuar' }))
        await screen.findByRole('region', { name: 'Validação' })

        expect(
          within(status()).getByText('A última validação não terminou com sucesso. Valide de novo para continuar para a revisão.'),
        ).toBeInTheDocument()
        expect(continueButton()).toBeDisabled()
        expect(within(await report()).getByText('Validação anterior, só para consulta')).toBeInTheDocument()
      })

      it('zero elegíveis seguido de falha continua sem avanço', async () => {
        let attempts = 0
        stubCampaignFlow(undefined, {
          upload: () => {
            attempts += 1
            return attempts === 1 ? json({ ...UPLOAD, valid: 0, skipped: 4 }) : serverError()
          },
        })
        const user = userEvent.setup()
        await readyToValidate(user)
        await validate(user)
        await within(status()).findByText('Validação concluída, sem contatos elegíveis')
        expect(continueButton()).toBeDisabled()

        await validate(user)

        await validationPanel().findByText('Erro interno.')
        expect(continueButton()).toBeDisabled()
        expect(reviewStepButton()).toBeDisabled()
      })
    })

    describe('UX-01B: prévia por destinatário e desfechos', () => {
      type Body = { params: string[] | Record<string, string>; header_value: string | null }
      type Tpl = typeof TEMPLATE & { header_type: string }
      const EN: Tpl = {
        ...TEMPLATE,
        id: 4,
        language: 'en_US',
        body_text: 'Hi {{1}}',
        buttons: [{ index: 0, type: 'QUICK_REPLY', text: 'I am interested' }],
      }
      const NAMED: Tpl = {
        ...TEMPLATE,
        id: 5,
        name: 'boas_vindas',
        parameter_format: 'NAMED',
        body_text: 'Olá {{nome}}',
        body_param_names: ['nome'],
        buttons: [],
      }
      const MEDIA: Tpl = { ...TEMPLATE, id: 6, name: 'promo_foto', header_type: 'IMAGE', buttons: [] }
      const URL_ONLY: Tpl = { ...TEMPLATE, id: 7, name: 'site_link', buttons: [{ index: 0, type: 'URL', text: 'Ver site' }] }
      const PHONE_ONLY: Tpl = {
        ...TEMPLATE,
        id: 8,
        name: 'ligar_loja',
        buttons: [{ index: 0, type: 'PHONE_NUMBER', text: 'Ligar para a loja' }],
      }
      const MIXED: Tpl = {
        ...TEMPLATE,
        id: 9,
        name: 'misto',
        buttons: [
          { index: 0, type: 'QUICK_REPLY', text: 'Tenho interesse' },
          { index: 1, type: 'URL', text: 'Ver site' },
          { index: 2, type: 'PHONE_NUMBER', text: 'Ligar para a loja' },
          { index: 3, type: 'QUICK_REPLY', text: 'Parar promoções' },
        ],
      }
      const ALL = [TEMPLATE, EN, NAMED, MEDIA, URL_ONLY, PHONE_ONLY, MIXED]

      /** Como o backend: troca as variáveis, deixa {{x}} visível quando falta e acusa mídia sem https. */
      function render(template: Tpl, body: Body) {
        const errors: string[] = []
        const text = template.body_text.replace(/\{\{(\w+)\}\}/g, (match, key: string) => {
          const value = Array.isArray(body.params) ? body.params[Number(key) - 1] : body.params[key]
          if (!value) errors.push(`O parâmetro {{${key}}} está vazio.`)
          return value || match
        })
        if (template.header_type === 'IMAGE' && !body.header_value?.startsWith('https://')) {
          errors.push('O cabeçalho precisa de uma URL https.')
        }
        return json({
          preview: {
            header: template.header_type === 'NONE' ? null : { type: template.header_type, value: body.header_value },
            body: text,
            footer: null,
            buttons: template.buttons.map(({ text: label }) => label),
          },
          errors,
          issues: [],
          valid: errors.length === 0,
        })
      }

      function stubPreviews(
        respond: (template: Tpl, body: Body) => Response | Promise<Response> = render,
        flow: Parameters<typeof stubCampaignFlow>[1] = {},
      ) {
        const base = stubCampaignFlow(undefined, flow)
        const calls: { id: number; body: Body }[] = []
        const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
          const { pathname } = new URL(String(input))
          if (pathname === '/templates') return json(ALL)
          const detail = /^\/templates\/(\d+)$/.exec(pathname)
          if (detail) return json({ ...ALL.find(({ id }) => id === Number(detail[1])), issues: [] })
          const preview = /^\/templates\/(\d+)\/preview$/.exec(pathname)
          if (preview) {
            const template = ALL.find(({ id }) => id === Number(preview[1])) as Tpl
            const body = JSON.parse(String(init?.body)) as Body
            calls.push({ id: template.id, body })
            return respond(template, body)
          }
          return base(input, init)
        })
        vi.stubGlobal('fetch', fetchMock)
        return { fetchMock, calls }
      }

      const previewRegion = () => within(screen.getByRole('region', { name: 'Prévia da mensagem' }))
      const next = () => previewRegion().getByRole('button', { name: 'Próximo destinatário' })
      const previous = () => previewRegion().getByRole('button', { name: 'Destinatário anterior' })
      const position = () => previewRegion().getByRole('spinbutton', { name: /Destinatário/ })

      async function openWith(user: User, csv: string) {
        renderPage()
        await screen.findByRole('heading', { name: 'Nova campanha' })
        await user.upload(screen.getByLabelText('Arquivo CSV'), new File([csv], 'lista.csv', { type: 'text/csv' }))
        await user.click(screen.getByRole('button', { name: 'Continuar' }))
        await screen.findByRole('region', { name: 'Mensagem' })
      }

      it('navega entre destinatários, identifica a linha e só pede a prévia da linha aberta', async () => {
        const { calls } = stubPreviews()
        const user = userEvent.setup()
        await readyToValidate(user)

        expect(await previewRegion().findByText('Oi Ana')).toBeInTheDocument()
        expect(position()).toHaveValue(1)
        expect(previewRegion().getByText('de 4')).toBeInTheDocument()
        expect(previewRegion().getByText('5521*****4101')).toBeInTheDocument()
        expect(previous()).toBeDisabled()

        await user.click(next())
        expect(await previewRegion().findByText('Oi Bia')).toBeInTheDocument()
        expect(previewRegion().getByText('Bia')).toBeInTheDocument()

        await user.clear(position())
        await user.type(position(), '4')
        expect(await previewRegion().findByText('Oi Davi')).toBeInTheDocument()
        expect(next()).toBeDisabled()

        await user.click(previous())
        expect(await previewRegion().findByText('Oi Caio')).toBeInTheDocument()
        const asked = new Set(calls.map(({ body }) => JSON.stringify(body.params)))
        expect(asked).toEqual(new Set(['["Ana"]', '["Bia"]', '["Davi"]', '["Caio"]']))
      })

      it('CSV de uma linha desabilita anterior e próximo', async () => {
        stubPreviews()
        const user = userEvent.setup()
        await openWith(user, 'telefone;nome;opt_in;var1\n5521987654101;Ana;sim;Ana\n')
        await chooseOption(user, 'Template da campanha', 'oferta_produto (pt_BR)')

        expect(await previewRegion().findByText('Oi Ana')).toBeInTheDocument()
        expect(previous()).toBeDisabled()
        expect(next()).toBeDisabled()
        expect(previewRegion().getByText('de 1')).toBeInTheDocument()
      })

      it('acompanha template e idioma de cada linha no modo coluna, inclusive template ausente', async () => {
        stubPreviews()
        const user = userEvent.setup()
        await openWith(
          user,
          [
            'telefone;nome;opt_in;var1;template;idioma',
            '5521987654101;Ana;sim;Ana;oferta_produto;pt_BR',
            '5521987654102;Bia;sim;Bia;oferta_produto;en_US',
            '5521987654103;Caio;sim;Caio;inexistente;pt_BR',
            '5521987654104;Davi;sim;Davi;;',
          ].join('\n'),
        )
        const columnMode = screen.getByRole('radio', { name: /Template definido por coluna do CSV/ })
        if (!(columnMode as HTMLInputElement).checked) await user.click(columnMode)
        expect(screen.getByRole('combobox', { name: 'Coluna do template' })).toHaveTextContent('template')

        expect(await previewRegion().findByText('Oi Ana')).toBeInTheDocument()
        expect(previewRegion().getByText('oferta_produto (pt_BR)')).toBeInTheDocument()
        await user.click(next())
        expect(await previewRegion().findByText('Hi Bia')).toBeInTheDocument()
        expect(previewRegion().getByText('oferta_produto (en_US)')).toBeInTheDocument()
        expect(previewRegion().getByText('“I am interested”')).toBeInTheDocument()
        await user.click(next())
        expect(previewRegion().getByText(/O template “inexistente \(pt_BR\)” indicado nesta linha não está entre os aprovados/)).toBeInTheDocument()
        await user.click(next())
        expect(previewRegion().getByText(/Esta linha não indica template e não há template padrão/)).toBeInTheDocument()

        await chooseOption(user, 'Template padrão', 'boas_vindas (pt_BR)')
        expect(await previewRegion().findByText(/Olá/)).toBeInTheDocument()
      })

      it('troca de template no modo único atualiza a prévia; NAMED manda objeto e POSITIONAL, lista', async () => {
        const { calls } = stubPreviews()
        const user = userEvent.setup()
        await openWith(user, 'telefone;nome;opt_in;var1\n5521987654101;Ana;sim;Ana\n')
        await chooseOption(user, 'Template da campanha', 'oferta_produto (pt_BR)')
        expect(await previewRegion().findByText('Oi Ana')).toBeInTheDocument()

        await chooseOption(user, 'Template da campanha', 'boas_vindas (pt_BR)')

        expect(await previewRegion().findByText('Olá Ana')).toBeInTheDocument()
        expect(previewRegion().queryByText('Oi Ana')).not.toBeInTheDocument()
        expect(calls.find(({ id }) => id === 3)?.body.params).toEqual(['Ana'])
        expect(calls.find(({ id }) => id === 5)?.body.params).toEqual({ nome: 'Ana' })

        await chooseOption(user, 'Template da campanha', 'oferta_produto (en_US)')
        expect(await previewRegion().findByText('Hi Ana')).toBeInTheDocument()
      })

      it('variável sem valor aparece como pendência da linha', async () => {
        stubPreviews()
        const user = userEvent.setup()
        await openWith(user, 'telefone;nome;opt_in;var1\n5521987654101;Ana;sim;\n')
        await chooseOption(user, 'Template da campanha', 'oferta_produto (pt_BR)')

        const pending = await previewRegion().findByRole('list', { name: 'Pendências desta linha' })
        expect(pending).toHaveTextContent('O parâmetro {{1}} está vazio.')
      })

      it('mídia: URL inválida vira pendência e trocar o cabeçalho atualiza a prévia', async () => {
        const { calls } = stubPreviews()
        const user = userEvent.setup()
        await openWith(
          user,
          [
            'telefone;nome;opt_in;var1;imagem',
            '5521987654101;Ana;sim;Ana;https://cdn.exemplo.com/a.jpg',
            '5521987654102;Bia;sim;Bia;http://inseguro.exemplo.com/b.jpg',
          ].join('\n'),
        )
        await chooseOption(user, 'Template da campanha', 'promo_foto (pt_BR)')

        expect(await previewRegion().findByText('Oi Ana')).toBeInTheDocument()
        expect(previewRegion().queryByRole('list', { name: 'Pendências desta linha' })).not.toBeInTheDocument()
        await user.click(next())
        const pending = await previewRegion().findByRole('list', { name: 'Pendências desta linha' })
        expect(pending).toHaveTextContent('O cabeçalho precisa de uma URL https.')

        const header = within(screen.getByRole('region', { name: 'Cabeçalho' }))
        await user.click(header.getByRole('button', { name: 'Valor fixo' }))
        await user.type(header.getByLabelText('URL https da mídia'), 'https://cdn.exemplo.com/fixa.jpg')

        await waitFor(() =>
          expect(previewRegion().queryByRole('list', { name: 'Pendências desta linha' })).not.toBeInTheDocument(),
        )
        expect(calls.at(-1)?.body.header_value).toBe('https://cdn.exemplo.com/fixa.jpg')
      })

      it('falha na API de preview explica e permite tentar de novo', async () => {
        // 4xx não tem nova tentativa automática: a falha fica até a pessoa pedir de novo.
        let failing = true
        stubPreviews((template, body) => {
          const params = body.params as string[]
          if (params[0] === 'Bia' && failing) {
            return json({ error: { code: 'template_not_found', message: 'Template não encontrado.' } }, 404)
          }
          return render(template, body)
        })
        const user = userEvent.setup()
        await readyToValidate(user)
        await previewRegion().findByText('Oi Ana')

        await user.click(next())

        expect(await previewRegion().findByText(/Não foi possível montar a prévia/)).toBeInTheDocument()
        expect(previewRegion().queryByText('Oi Ana')).not.toBeInTheDocument()
        failing = false
        await user.click(previewRegion().getByRole('button', { name: 'Tentar de novo' }))
        expect(await previewRegion().findByText('Oi Bia')).toBeInTheDocument()
      })

      it('resposta atrasada de outra linha não sobrescreve a prévia atual', async () => {
        const pending = new Map<string, (response: Response) => void>()
        stubPreviews((template, body) => {
          const name = (body.params as string[])[0]
          if (name === 'Ana') return render(template, body)
          return new Promise<Response>((resolve) => pending.set(name, () => resolve(render(template, body))))
        })
        const user = userEvent.setup()
        await readyToValidate(user)
        await previewRegion().findByText('Oi Ana')

        await user.click(next())
        await user.click(next())
        await waitFor(() => expect([...pending.keys()]).toEqual(['Bia', 'Caio']))

        act(() => pending.get('Caio')?.(json({})))
        expect(await previewRegion().findByText('Oi Caio')).toBeInTheDocument()
        act(() => pending.get('Bia')?.(json({})))
        await new Promise((resolve) => setTimeout(resolve, 50))
        expect(previewRegion().getByText('Oi Caio')).toBeInTheDocument()
        expect(previewRegion().queryByText('Oi Bia')).not.toBeInTheDocument()
        expect(previewRegion().getByText('Caio')).toBeInTheDocument()
      })

      describe('linha excluída', () => {
        const RESULT = {
          ...UPLOAD,
          total: 4,
          valid: 2,
          skipped: 2,
          by_reason: { NO_OPT_IN: 2 },
          sample_invalid: [
            { row: 3, phone: '5521987654102', errors: [{ code: 'NO_OPT_IN', message: 'Sem opt-in.', level: 'error' }] },
            { row: 5, phone: '5521987654104', errors: [{ code: 'NO_OPT_IN', message: 'Sem opt-in.', level: 'error' }] },
          ],
        }

        it('identifica a exclusão com o motivo e nunca apresenta a linha como elegível', async () => {
          stubPreviews(render, { upload: () => json(RESULT) })
          const user = userEvent.setup()
          await readyToValidate(user)
          await previewRegion().findByText('Oi Ana')
          expect(previewRegion().getByText(/Ainda sem validação para o arquivo e o mapeamento atuais/)).toBeInTheDocument()

          await validate(user)

          expect(await previewRegion().findByText('Elegível para envio na última validação.')).toBeInTheDocument()
          await user.click(next())
          expect(await previewRegion().findByText('Excluída: esta linha não será enviada.')).toBeInTheDocument()
          expect(previewRegion().getByText('Sem opt-in', { selector: 'span' })).toBeInTheDocument()
          expect(previewRegion().queryByText('Elegível para envio na última validação.')).not.toBeInTheDocument()
          expect(previewRegion().getByText('Mensagem que seria montada para esta linha:')).toBeInTheDocument()

          await chooseOption(user, 'Coluna de {{1}}', 'nome')
          expect(await previewRegion().findByText(/Ainda sem validação/)).toBeInTheDocument()
          expect(previewRegion().queryByText('Excluída: esta linha não será enviada.')).not.toBeInTheDocument()
        })

        it('amostra incompleta: sem dado da linha, não afirma que é elegível', async () => {
          stubPreviews(render, { upload: () => json({ ...RESULT, valid: 1, skipped: 3 }) })
          const user = userEvent.setup()
          await readyToValidate(user)
          await validate(user)

          expect(await previewRegion().findByText(/O relatório não traz o resultado desta linha/)).toBeInTheDocument()
          expect(previewRegion().queryByText('Elegível para envio na última validação.')).not.toBeInTheDocument()
        })

        it('regressão UX-01A.2: depois de uma revalidação que falha, a linha volta a ficar sem validação', async () => {
          let attempts = 0
          stubPreviews(render, {
            upload: () => {
              attempts += 1
              return attempts === 1 ? json(RESULT) : json({ error: { code: 'internal', message: 'Erro interno.' } }, 500)
            },
          })
          const user = userEvent.setup()
          await readyToValidate(user)
          await validate(user)
          await previewRegion().findByText('Elegível para envio na última validação.')

          await validate(user)

          await screen.findByText('Erro interno.')
          expect(await previewRegion().findByText(/Ainda sem validação/)).toBeInTheDocument()
          expect(continueButton()).toBeDisabled()
        })
      })

      describe('UX-01B.1: desfechos por tipo de botão', () => {
        const legend = () => within(previewRegion().getByRole('region', { name: 'Desfechos dos botões' }))
        const buttonsSection = () => within(screen.getByRole('region', { name: 'Botões' }))
        const bubbleButtons = () => previewRegion().getAllByText(/^(Tenho interesse|Ver site|Ligar para a loja|Parar promoções)$/)

        async function openTemplate(user: User, option: string) {
          await openWith(user, 'telefone;nome;opt_in;var1\n5521987654101;Ana;sim;Ana\n')
          await chooseOption(user, 'Template da campanha', option)
          await previewRegion().findByText('Oi Ana')
        }

        it('só resposta rápida: um desfecho por botão, com legenda e aviso de classificação pendente', async () => {
          stubPreviews()
          const user = userEvent.setup()
          await openTemplate(user, 'oferta_produto (pt_BR)')

          expect(buttonsSection().getAllByRole('combobox')).toHaveLength(2)
          expect(buttonsSection().queryByText(/Ação externa/)).not.toBeInTheDocument()
          expect(legend().getByRole('heading', { name: 'Como cada resposta será classificada' })).toBeInTheDocument()
          expect(legend().getByText(/não foi comprovada em produção/)).toBeInTheDocument()
        })

        it('só URL: sem desfecho a escolher, explicado como ação externa e preservado na prévia', async () => {
          stubPreviews()
          const user = userEvent.setup()
          await openTemplate(user, 'site_link (pt_BR)')

          expect(buttonsSection().queryByRole('combobox')).not.toBeInTheDocument()
          expect(buttonsSection().getByText('Botão 1: Ver site')).toBeInTheDocument()
          expect(buttonsSection().getByText(/Ação externa: abre o link aprovado no template\. O clique não volta como resposta/)).toBeInTheDocument()
          expect(legend().getByRole('heading', { name: 'Botões deste template' })).toBeInTheDocument()
          expect(legend().getByText('“Ver site”').parentElement).toHaveTextContent('Link')
          expect(legend().getByText(/Sem resposta para classificar/)).toBeInTheDocument()
          expect(legend().queryByText(/Interesse|Automático pelo texto/)).not.toBeInTheDocument()
          expect(legend().queryByText(/não foi comprovada em produção/)).not.toBeInTheDocument()
          expect(bubbleButtons().map((node) => node.textContent)).toEqual(['Ver site'])
        })

        it('só telefone: sem desfecho a escolher, explicado como ligação', async () => {
          stubPreviews()
          const user = userEvent.setup()
          await openTemplate(user, 'ligar_loja (pt_BR)')

          expect(buttonsSection().queryByRole('combobox')).not.toBeInTheDocument()
          expect(buttonsSection().getByText(/inicia uma ligação para o número aprovado no template/)).toBeInTheDocument()
          expect(legend().getByText('“Ligar para a loja”').parentElement).toHaveTextContent('Ligação')
          expect(bubbleButtons().map((node) => node.textContent)).toEqual(['Ligar para a loja'])
        })

        it('misto: só as respostas rápidas têm desfecho; a legenda acompanha a troca e o opt-out', async () => {
          stubPreviews()
          const user = userEvent.setup()
          await openTemplate(user, 'misto (pt_BR)')

          expect(buttonsSection().getAllByRole('combobox')).toHaveLength(2)
          expect(screen.getByRole('combobox', { name: 'Botão 1: Tenho interesse' })).toBeInTheDocument()
          expect(screen.getByRole('combobox', { name: 'Botão 4: Parar promoções' })).toBeInTheDocument()
          expect(screen.queryByRole('combobox', { name: /Botão 2|Botão 3/ })).not.toBeInTheDocument()
          expect(legend().getByText('“Tenho interesse”').parentElement).toHaveTextContent('Interesse')
          expect(legend().getByText('“Ver site”').parentElement).toHaveTextContent('Link')
          expect(legend().getByText('“Ligar para a loja”').parentElement).toHaveTextContent('Ligação')
          expect(legend().getByText('“Parar promoções”').parentElement).toHaveTextContent('Opt-out')

          await chooseOption(user, 'Botão 1: Tenho interesse', 'Rejeição')
          await chooseOption(user, 'Botão 4: Parar promoções', 'Outro')

          expect(legend().getByText('“Tenho interesse”').parentElement).toHaveTextContent('Rejeição')
          expect(legend().getByText('“Parar promoções”').parentElement).toHaveTextContent('Outro')
          expect(legend().getByText(/Este botão sempre descadastra o contato/)).toBeInTheDocument()
          expect(bubbleButtons().map((node) => node.textContent)).toEqual([
            'Tenho interesse',
            'Ver site',
            'Ligar para a loja',
            'Parar promoções',
          ])
        })

        it('UX-01B.2: o PATCH só leva desfechos de resposta rápida', async () => {
          const { fetchMock } = stubPreviews()
          const user = userEvent.setup()
          await openTemplate(user, 'misto (pt_BR)')
          await user.click(screen.getByRole('checkbox', { name: /Entendi e quero validar/ }))
          await user.click(screen.getByRole('button', { name: 'Validar destinatários' }))
          await screen.findByRole('region', { name: 'Resultado da validação' })

          const patch = fetchMock.mock.calls.find(([, init]) => init?.method === 'PATCH')
          // Índices 1 (link) e 2 (ligação) ficam de fora: o contrato de button_outcomes é o mesmo.
          expect(JSON.parse(String(patch?.[1]?.body)).button_outcomes).toEqual({ '0': 'interest', '3': 'opt_out' })
        })
      })

      describe('UX-01B.2: rascunhos com desfechos antigos', () => {
        const LEGACY = { '0': 'interest', '1': 'interest', '2': 'interest', '3': 'opt_out' } as const
        const DETAILS = { ...initialWizardState().details, name: 'Bodytech' }
        const signatureOf = (template: Tpl) => JSON.stringify(template.buttons.map(({ index, text }) => [index, [text]]))
        const patches = (fetchMock: ReturnType<typeof stubApi>) =>
          fetchMock.mock.calls.filter(([, init]) => init?.method === 'PATCH')
        const bodyOf = (call: Parameters<typeof fetch>) => JSON.parse(String(call[1]?.body)) as Record<string, unknown>

        function saveDraft(template: Tpl, outcomes: Record<string, string>, extra: Partial<ReturnType<typeof initialWizardState>> = {}) {
          saveWizard(USER.id, {
            ...initialWizardState(),
            campaignId: 7,
            details: DETAILS,
            savedDetails: DETAILS,
            savedOutcomes: outcomes as never,
            baseConfigVersion: 0,
            mapping: {
              ...initialWizardState().mapping,
              phone: 'telefone',
              name: 'nome',
              optIn: 'opt_in',
              template: { mode: 'fixed', templateId: template.id },
              variables: { '1': { source: 'column', column: 'var1' } },
              outcomes: outcomes as never,
              buttonsSignature: signatureOf(template),
            },
            ...extra,
          })
        }

        const server = (overrides: Record<string, unknown> = {}) => ({
          current: { ...FILE_CAMPAIGN, button_outcomes: LEGACY, ...overrides } as Record<string, unknown>,
        })

        async function resumeToMapping(user: User) {
          renderPage()
          await user.click(await screen.findByRole('button', { name: 'Retomar campanha' }))
          await user.upload(await screen.findByLabelText('Arquivo CSV'), new File([CSV], 'Bodytech maio.csv', { type: 'text/csv' }))
          await screen.findByText(/4 linhas no total/)
          await user.click(screen.getByRole('button', { name: 'Continuar' }))
          await screen.findByRole('region', { name: 'Botões' })
        }

        it('avisa o ajuste, preserva as respostas rápidas e grava pelo PATCH com a versão', async () => {
          const store = server()
          const { fetchMock } = stubPreviews(render, { store })
          saveDraft(MIXED, LEGACY)
          const user = userEvent.setup()
          await resumeToMapping(user)

          const notice = within(screen.getByRole('region', { name: 'Botões' })).getByRole('note')
          expect(notice).toHaveTextContent('Desfechos salvos que serão ajustados')
          expect(notice).toHaveTextContent('Botão 2 (Link), Botão 3 (Ligação)')
          expect(notice).toHaveTextContent('será removido quando você validar')
          expect(patches(fetchMock)).toHaveLength(0)
          expect(screen.getByRole('combobox', { name: 'Botão 4: Parar promoções' })).toHaveTextContent('Opt-out')

          await user.click(screen.getByRole('checkbox', { name: /Entendi e quero validar/ }))
          await user.click(screen.getByRole('button', { name: 'Validar destinatários' }))
          await screen.findByRole('region', { name: 'Resultado da validação' })

          expect(patches(fetchMock)).toHaveLength(1)
          expect(bodyOf(patches(fetchMock)[0])).toEqual({
            button_outcomes: { '0': 'interest', '3': 'opt_out' },
            expected_config_version: 0,
          })
          expect(store.current).toMatchObject({ button_outcomes: { '0': 'interest', '3': 'opt_out' }, config_version: 1 })
          await waitFor(() => expect(screen.queryByText('Desfechos salvos que serão ajustados')).not.toBeInTheDocument())

          await user.click(continueButton())
          expect(await screen.findByRole('button', { name: 'Confirmar estes valores' })).toBeInTheDocument()
          expect(screen.queryByText('Configuração revisada.')).not.toBeInTheDocument()
        })

        it('conflito 409 no PATCH: não envia o arquivo; resolvido, grava com a versão atual', async () => {
          const store = server()
          const { fetchMock } = stubPreviews(render, { store })
          saveDraft(MIXED, LEGACY)
          const user = userEvent.setup()
          await resumeToMapping(user)
          await screen.findByText('Desfechos salvos que serão ajustados')
          // Outra aba grava antes desta tela saber.
          const remote = { '0': 'rejection', '1': 'interest', '3': 'opt_out' }
          store.current = { ...store.current, button_outcomes: remote, config_version: 5 }

          await user.click(screen.getByRole('checkbox', { name: /Entendi e quero validar/ }))
          await user.click(screen.getByRole('button', { name: 'Validar destinatários' }))

          expect(await screen.findByRole('button', { name: 'Usar os valores atuais' })).toBeInTheDocument()
          expect(patches(fetchMock)).toHaveLength(1)
          expect(bodyOf(patches(fetchMock)[0])).toMatchObject({ expected_config_version: 0 })
          expect(posts(fetchMock, '/campaigns/7/recipients')).toHaveLength(0)
          expect(store.current.button_outcomes).toEqual(remote)

          await user.click(screen.getByRole('button', { name: 'Usar os valores atuais' }))
          // Os valores atuais também têm desfecho sem efeito (índice 1): o ajuste é avisado de novo.
          expect(await screen.findByText('Desfechos salvos que serão ajustados')).toBeInTheDocument()
          await user.click(screen.getByRole('button', { name: 'Validar destinatários' }))
          await screen.findByRole('region', { name: 'Resultado da validação' })

          expect(bodyOf(patches(fetchMock)[1])).toEqual({
            button_outcomes: { '0': 'rejection', '3': 'opt_out' },
            expected_config_version: 5,
          })
        })

        it('template não identificado: nenhum desfecho é removido nem avisado', async () => {
          const store = server()
          const { fetchMock } = stubPreviews(render, { store })
          // Template 99 não existe na lista: não há como saber o tipo dos botões.
          saveDraft({ ...MIXED, id: 99 }, LEGACY)
          const user = userEvent.setup()
          renderPage()
          await user.click(await screen.findByRole('button', { name: 'Retomar campanha' }))
          await user.upload(await screen.findByLabelText('Arquivo CSV'), new File([CSV], 'Bodytech maio.csv', { type: 'text/csv' }))
          await screen.findByText(/4 linhas no total/)
          await user.click(screen.getByRole('button', { name: 'Continuar' }))
          await screen.findByRole('region', { name: 'Mensagem' })

          expect(screen.queryByText('Desfechos salvos que serão ajustados')).not.toBeInTheDocument()
          expect(loadWizard(USER.id)?.mapping.outcomes).toEqual(LEGACY)
          expect(patches(fetchMock)).toHaveLength(0)
        })

        it('campanha que já saiu de rascunho não é alterada', async () => {
          const store = server({ status: 'running' })
          const { fetchMock } = stubPreviews(render, { store })
          saveDraft(MIXED, LEGACY)
          renderPage()

          await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/campanhas/7'))
          expect(patches(fetchMock)).toHaveLength(0)
          expect(store.current.button_outcomes).toEqual(LEGACY)
        })

        describe('revisão retomada direto na etapa 3', () => {
          const validated = { lastUpload: { signature: null, result: { ...UPLOAD, sample_invalid: [] } }, reviewedRecipientsVersion: 2, reviewedConfigVersion: 0 }

          async function openStartDialog(user: User) {
            renderPage()
            await user.click(await screen.findByRole('button', { name: 'Retomar campanha' }))
            await screen.findByRole('region', { name: 'Configuração de envio' })
            const start = await screen.findByRole('button', { name: 'Revisar e disparar' })
            await waitFor(() => expect(start).toBeEnabled())
            await user.click(start)
            return within(await screen.findByRole('dialog'))
          }

          it('falso opt-out em botão de link: sem aviso no diálogo, marcado como sem efeito', async () => {
            stubPreviews(render, { store: server({ button_outcomes: { '0': 'opt_out' } }) })
            saveDraft(URL_ONLY, { '0': 'opt_out' }, validated)
            const user = userEvent.setup()
            renderPage()
            await user.click(await screen.findByRole('button', { name: 'Retomar campanha' }))

            expect(await screen.findByText('Desfechos sem efeito na configuração')).toBeInTheDocument()
            expect(screen.getByText(/Botão 1 não é resposta rápida/)).toBeInTheDocument()
            expect(within(screen.getByRole('region', { name: 'Configuração de envio' })).getByText('Botão 1: Opt-out (sem efeito)')).toBeInTheDocument()
            const start = await screen.findByRole('button', { name: 'Revisar e disparar' })
            await waitFor(() => expect(start).toBeEnabled())
            await user.click(start)
            const dialog = within(await screen.findByRole('dialog'))
            expect(dialog.queryByText(/Quem tocar em um botão com desfecho Opt-out/)).not.toBeInTheDocument()
            expect(dialog.getByText('Botão 1: Opt-out (sem efeito)')).toBeInTheDocument()
          })

          it('opt-out válido em resposta rápida continua avisado', async () => {
            stubPreviews(render, { store: server({ button_outcomes: { '0': 'interest', '1': 'opt_out' } }) })
            saveDraft(TEMPLATE, { '0': 'interest', '1': 'opt_out' }, validated)
            const user = userEvent.setup()

            const dialog = await openStartDialog(user)

            expect(dialog.getByText('Quem tocar em um botão com desfecho Opt-out é descadastrado.')).toBeInTheDocument()
            expect(dialog.getByText('Botão 1: Interesse · Botão 2: Opt-out')).toBeInTheDocument()
            expect(screen.queryByText('Desfechos sem efeito na configuração')).not.toBeInTheDocument()
          })
        })
      })

      describe('desfechos dos botões', () => {
        const legend = () => within(previewRegion().getByRole('region', { name: 'Desfechos dos botões' }))
        const outcomeOf = (text: string) => legend().getByText(text).parentElement as HTMLElement

        it('mostra o texto aprovado de cada botão com o desfecho e explica que não muda o WhatsApp', async () => {
          stubPreviews()
          const user = userEvent.setup()
          await readyToValidate(user)
          await previewRegion().findByText('Oi Ana')

          expect(outcomeOf('“Tenho interesse”')).toHaveTextContent('Interesse')
          expect(outcomeOf('“Parar promoções”')).toHaveTextContent('Opt-out')
          expect(legend().getByText(/futura resposta a cada botão de resposta rápida será classificada/)).toBeInTheDocument()
          expect(legend().getByText(/O texto, o link, o telefone e o comportamento dos botões no WhatsApp continuam/)).toBeInTheDocument()
          expect(legend().getByText(/não foi comprovada em produção/)).toBeInTheDocument()
        })

        it('alterar o desfecho atualiza a legenda na hora, sem mudar o texto do botão nem pedir outra prévia', async () => {
          const { calls } = stubPreviews()
          const user = userEvent.setup()
          await readyToValidate(user)
          await previewRegion().findByText('Oi Ana')
          const before = calls.length

          await chooseOption(user, 'Botão 1: Tenho interesse', 'Rejeição')

          expect(outcomeOf('“Tenho interesse”')).toHaveTextContent('Rejeição')
          expect(previewRegion().getByText('Tenho interesse')).toBeInTheDocument()
          expect(calls).toHaveLength(before)
        })

        it('opt-out: outro desfecho no botão de descadastro avisa que ele continua descadastrando', async () => {
          stubPreviews()
          const user = userEvent.setup()
          await readyToValidate(user)
          await previewRegion().findByText('Oi Ana')
          expect(legend().queryByText(/sempre descadastra/)).not.toBeInTheDocument()

          await chooseOption(user, 'Botão 2: Parar promoções', 'Outro')

          expect(outcomeOf('“Parar promoções”')).toHaveTextContent('Outro')
          expect(legend().getByText(/Este botão sempre descadastra o contato/)).toBeInTheDocument()
          expect(previewRegion().getByText('Parar promoções')).toBeInTheDocument()
        })
      })
    })

    describe('concorrência', () => {
      // Mesmo nome, tamanho e data; só o conteúdo muda.
      const sameMetadata = (from: string, to: string) =>
        new File([CSV.replace(from, to)], 'Bodytech maio.csv', { type: 'text/csv', lastModified: 1000 })
      const FIRST = sameMetadata('Ana', 'Ana')
      const SECOND = sameMetadata('Ana', 'Bia')

      function deferredUploads() {
        const pending: ((response: Response) => void)[] = []
        const upload = () => new Promise<Response>((resolve) => pending.push(resolve))
        return { pending, upload }
      }

      async function validateFirstFile(user: User, fetchMock: ReturnType<typeof stubApi>) {
        renderPage()
        await screen.findByRole('heading', { name: 'Nova campanha' })
        await user.upload(screen.getByLabelText('Arquivo CSV'), FIRST)
        await screen.findByText(/4 linhas no total/)
        await user.click(screen.getByRole('button', { name: 'Continuar' }))
        await chooseOption(user, 'Template da campanha', 'oferta_produto (pt_BR)')
        await screen.findByRole('region', { name: 'Botões' })
        await validate(user)
        await waitFor(() => expect(uploads(fetchMock)).toHaveLength(1))
      }

      async function swapFile(user: User, file: File) {
        await user.click(screen.getByRole('button', { name: 'Voltar' }))
        await user.upload(await screen.findByLabelText('Arquivo CSV'), file)
        await user.click(await screen.findByRole('button', { name: 'Continuar' }))
        await screen.findByRole('region', { name: 'Contatos' })
      }

      it('resposta antiga não autoriza outro arquivo com os mesmos metadados', async () => {
        const { pending, upload } = deferredUploads()
        const fetchMock = stubCampaignFlow(undefined, { upload })
        const user = userEvent.setup()
        await validateFirstFile(user, fetchMock)

        await swapFile(user, SECOND)
        pending[0](json(UPLOAD))

        expect(await screen.findByText('Relatório desatualizado')).toBeInTheDocument()
        expect(continueButton()).toBeDisabled()
      })

      it('não abre um segundo upload até a resposta antiga chegar', async () => {
        const { pending, upload } = deferredUploads()
        const fetchMock = stubCampaignFlow(undefined, { upload })
        const user = userEvent.setup()
        await validateFirstFile(user, fetchMock)

        await swapFile(user, SECOND)
        await user.click(confirmation())

        expect(validateButton()).toBeDisabled()
        expect(screen.getByText('Aguarde o fim da validação em andamento.')).toBeInTheDocument()
        expect(uploads(fetchMock)).toHaveLength(1)
        pending[0](json(UPLOAD))
        await screen.findByText('Relatório desatualizado')
      })

      it('revalidar envia o arquivo atual e só essa resposta libera a Tela 3', async () => {
        const { pending, upload } = deferredUploads()
        const fetchMock = stubCampaignFlow(undefined, { upload })
        const user = userEvent.setup()
        await validateFirstFile(user, fetchMock)
        await swapFile(user, SECOND)
        pending[0](json(UPLOAD))
        await screen.findByText('Relatório desatualizado')

        await validate(user)
        await waitFor(() => expect(uploads(fetchMock)).toHaveLength(2))
        expect(continueButton()).toBeDisabled()
        pending[1](json({ ...UPLOAD, valid: 4, skipped: 0 }))

        await waitFor(() => expect(continueButton()).toBeEnabled())
        expect(screen.queryByText('Relatório desatualizado')).not.toBeInTheDocument()
        const sent = uploads(fetchMock).map((call) => {
          const body = call[1]?.body as FormData
          return body.get('file') as File
        })
        expect(sent[0]).toBe(FIRST)
        expect(sent[1]).toBe(SECOND)
      })

      it('resposta antiga chega depois de mudar o mapeamento', async () => {
        const { pending, upload } = deferredUploads()
        const fetchMock = stubCampaignFlow(undefined, { upload })
        const user = userEvent.setup()
        await validateFirstFile(user, fetchMock)

        await chooseOption(user, 'Coluna de {{1}}', 'telefone')
        pending[0](json(UPLOAD))

        expect(await screen.findByText('Relatório desatualizado')).toBeInTheDocument()
        expect(continueButton()).toBeDisabled()
      })

      it('upload antigo que falha depois da troca libera nova tentativa sem autorizar nada', async () => {
        const { pending, upload } = deferredUploads()
        const fetchMock = stubCampaignFlow(undefined, { upload })
        const user = userEvent.setup()
        await validateFirstFile(user, fetchMock)

        await swapFile(user, SECOND)
        pending[0](json({ error: { code: 'invalid_csv', message: 'CSV ilegível.' } }, 422))
        await user.click(confirmation())

        await waitFor(() => expect(validateButton()).toBeEnabled())
        expect(continueButton()).toBeDisabled()
      })

      it('recarregar com relatório vencido não abre a Tela 3', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        const { unmount } = renderPage()
        await fillFirstStep(user)
        await user.click(screen.getByRole('button', { name: 'Continuar' }))
        await chooseOption(user, 'Template da campanha', 'oferta_produto (pt_BR)')
        await screen.findByRole('region', { name: 'Botões' })
        await validate(user)
        await report()
        await chooseOption(user, 'Coluna de {{1}}', 'telefone')
        await screen.findByText('Relatório desatualizado')

        unmount()
        renderPage()
        await user.click(await screen.findByRole('button', { name: 'Retomar campanha' }))

        expect(await screen.findByRole('region', { name: 'Campanha e arquivo' })).toBeInTheDocument()
        expect(screen.queryByRole('region', { name: 'Preview por destinatário' })).not.toBeInTheDocument()
      })
    })

    describe('UX-01A: clareza do assistente', () => {
      const RATE = 'Ritmo (mensagens por segundo)'

      async function openReviewScreen(user: User) {
        await readyToValidate(user)
        await validate(user)
        await report()
        await user.click(continueButton())
        return screen.findByRole('region', { name: 'Configuração de envio' })
      }

      async function openMappingWith(user: User, csv: string) {
        renderPage()
        await screen.findByRole('heading', { name: 'Nova campanha' })
        await user.upload(screen.getByLabelText('Arquivo CSV'), new File([csv], 'lista.csv', { type: 'text/csv' }))
        await user.click(screen.getByRole('button', { name: 'Continuar' }))
        await screen.findByRole('region', { name: 'Mensagem' })
      }

      it('a escolha da mensagem vem antes dos contatos, com as duas opções explicadas', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        await openMappingWith(user, CSV)

        const message = screen.getByRole('region', { name: 'Mensagem' })
        const contacts = screen.getByRole('region', { name: 'Contatos' })
        expect(message.compareDocumentPosition(contacts) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
        const group = within(message).getByRole('group', { name: 'Como escolher o template' })
        expect(within(group).getByRole('radio', { name: /Mesmo template para todos/ })).toBeChecked()
        expect(within(group).getByRole('radio', { name: /Template definido por coluna do CSV/ })).not.toBeChecked()
        expect(within(group).getByText(/Cada linha do arquivo indica qual template recebe/)).toBeInTheDocument()
        // Sem coluna de template no arquivo, não há sugestão.
        expect(within(message).queryByText(/Seu arquivo tem a coluna/)).not.toBeInTheDocument()
      })

      it('pelo teclado, a opção por coluna troca os campos sem trocar de etapa', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        await openMappingWith(user, CSV)

        const column = screen.getByRole('radio', { name: /Template definido por coluna do CSV/ })
        column.focus()
        await user.keyboard(' ')

        expect(column).toBeChecked()
        expect(screen.getByRole('combobox', { name: 'Coluna do template' })).toBeInTheDocument()
        expect(screen.queryByRole('combobox', { name: 'Template da campanha' })).not.toBeInTheDocument()
        expect(screen.getByRole('region', { name: 'Mapeamento e validação' })).toBeInTheDocument()
      })

      it('arquivo com coluna de template: já vem por coluna, explica, e a volta ao modo único é respeitada', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        await openMappingWith(user, 'telefone;nome;template\n5521987654101;Ana;oferta_produto\n')

        const message = screen.getByRole('region', { name: 'Mensagem' })
        expect(screen.getByRole('radio', { name: /Template definido por coluna do CSV/ })).toBeChecked()
        expect(screen.getByRole('combobox', { name: 'Coluna do template' })).toHaveTextContent('template')
        expect(within(message).getByText(/cada linha usa o template indicado nela/)).toBeInTheDocument()

        await user.click(screen.getByRole('radio', { name: /Mesmo template para todos/ }))

        // A escolha da pessoa vale: a sugestão aparece, mas não troca o modo sozinha.
        expect(screen.getByRole('radio', { name: /Mesmo template para todos/ })).toBeChecked()
        expect(within(message).getByText(/Seu arquivo tem a coluna “template”. Se cada linha/)).toBeInTheDocument()
        expect(screen.getByRole('combobox', { name: 'Template da campanha' })).toBeInTheDocument()

        await user.click(within(message).getByRole('button', { name: 'Usar a coluna “template”' }))

        expect(screen.getByRole('radio', { name: /Template definido por coluna do CSV/ })).toBeChecked()
        expect(screen.getByRole('combobox', { name: 'Coluna do template' })).toHaveTextContent('template')
      })

      it('a subnavegação marca o que falta e leva o foco à seção', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        await openMappingWith(user, CSV)

        const nav = within(screen.getByRole('navigation', { name: 'Seções desta etapa' }))
        expect(nav.getByRole('link', { name: 'Mensagem, pendente' })).toBeInTheDocument()
        expect(nav.getByRole('link', { name: 'Contatos, concluída' })).toBeInTheDocument()
        expect(nav.getByRole('link', { name: 'Validar, pendente' })).toBeInTheDocument()
        expect(nav.queryByRole('link', { name: /Botões/ })).not.toBeInTheDocument()

        await chooseOption(user, 'Template da campanha', 'oferta_produto (pt_BR)')

        expect(await nav.findByRole('link', { name: 'Mensagem, concluída' })).toBeInTheDocument()
        await user.click(nav.getByRole('link', { name: /^Botões/ }))
        const buttons = screen.getByRole('region', { name: 'Botões' })
        expect(buttons.parentElement).toHaveFocus()
      })

      it('o que falta para validar aparece junto do botão de validar', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        await openMappingWith(user, CSV)

        const panel = within(screen.getByRole('region', { name: 'Validação' }))
        expect(panel.getByText('Falta para validar')).toBeInTheDocument()
        expect(panel.getByText('Escolha o template.')).toBeInTheDocument()
        expect(panel.getByRole('button', { name: 'Validar destinatários' })).toBeDisabled()

        await chooseOption(user, 'Template da campanha', 'oferta_produto (pt_BR)')

        await waitFor(() => expect(panel.queryByText('Falta para validar')).not.toBeInTheDocument())
      })

      it('o relatório separa problemas do arquivo de proteções de contato, com o motivo', async () => {
        stubCampaignFlow(undefined, {
          upload: () =>
            json({
              ...UPLOAD,
              by_reason: { INVALID_PHONE: 1, FREQUENCY_CAP: 1, SUPPRESSED: 1 },
              sample_invalid: [],
            }),
        })
        const user = userEvent.setup()
        await readyToValidate(user)
        await validate(user)

        const panel = within(await report())
        expect(
          panel.getByText((_, element) =>
            element?.tagName === 'P' && element.textContent === '2 de 4 linhas estão prontas para envio.',
          ),
        ).toBeInTheDocument()
        const file = panel.getByRole('heading', { name: 'Problemas no arquivo ou no mapeamento' }).closest('div')
          ?.parentElement as HTMLElement
        const protection = panel
          .getByRole('heading', { name: 'Proteções de contato (não é erro do arquivo)' })
          .closest('div')?.parentElement as HTMLElement
        expect(within(file).getByText('Telefone inválido')).toBeInTheDocument()
        expect(within(file).queryByText('Recebeu marketing recentemente')).not.toBeInTheDocument()
        expect(within(protection).getByText('Recebeu marketing recentemente')).toBeInTheDocument()
        expect(within(protection).getByText(/inclusive em campanhas de teste/)).toBeInTheDocument()
        expect(within(protection).getByText('Na lista de supressão')).toBeInTheDocument()
        expect(within(protection).queryByText('Telefone inválido')).not.toBeInTheDocument()
        expect(panel.getByRole('button', { name: 'Baixar linhas excluídas, com o motivo' })).toBeEnabled()
      })

      it('só proteções de contato: não mostra o grupo de problemas do arquivo', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        await readyToValidate(user)
        await validate(user)

        const panel = within(await report())
        expect(panel.getByRole('heading', { name: 'Proteções de contato (não é erro do arquivo)' })).toBeInTheDocument()
        expect(panel.queryByRole('heading', { name: 'Problemas no arquivo ou no mapeamento' })).not.toBeInTheDocument()
      })

      it('a Tela 1 explica o horário permitido como faixa diária, sem recorrência', async () => {
        stubCampaignFlow()
        renderPage()
        await screen.findByRole('heading', { name: 'Nova campanha' })

        const window = within(screen.getByRole('group', { name: 'Horário permitido para envio' }))
        expect(window.getByLabelText('Enviar a partir de')).toHaveAttribute('type', 'time')
        expect(window.getByLabelText('Enviar até')).toHaveAttribute('type', 'time')
        expect(window.getByText(/Não define o início da campanha/)).toBeInTheDocument()
        expect(window.getByText(/não faz a campanha se repetir/)).toBeInTheDocument()
        expect(screen.getByText(/não pela fatura/)).toBeInTheDocument()
      })

      it('a Tela 3 separa início, horário, novas tentativas e recorrência, sem prometer uma mensagem só', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        await openReviewScreen(user)

        const start = screen.getByRole('region', { name: 'Início da campanha' })
        expect(within(start).getByRole('radio', { name: 'Iniciar agora' })).toBeChecked()
        expect(within(start).getByRole('radio', { name: 'Agendar início' })).not.toBeChecked()
        for (const term of ['Início', 'Horário permitido', 'Novas tentativas', 'Recorrência']) {
          expect(within(start).getByText(term, { selector: 'dt' })).toBeInTheDocument()
        }
        expect(within(start).getByText(/Não existe: a campanha não se repete/)).toBeInTheDocument()
        expect(start).not.toHaveTextContent(/uma única mensagem|exatamente uma|diariamente/)
      })

      it('a confirmação diz o que fica travado e o que continua possível', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        const config = within(await openReviewScreen(user))

        expect(config.getByText(/Ao iniciar, eles ficam travados/)).toBeInTheDocument()
        expect(config.getByText(/só é possível pausar, retomar ou cancelar/)).toBeInTheDocument()
        expect(config.getByText(/não pela fatura/)).toBeInTheDocument()

        await user.click(config.getByRole('button', { name: 'Confirmar estes valores' }))

        expect(await config.findByText('Configuração revisada.')).toBeInTheDocument()
        expect(config.getByText('Se algum valor mudar, será preciso confirmar de novo.')).toBeInTheDocument()
      })

      it('Alterar o ritmo volta ao campo, preserva o resto e pede nova confirmação', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        const config = within(await openReviewScreen(user))
        await user.click(config.getByRole('button', { name: 'Confirmar estes valores' }))
        await config.findByText('Configuração revisada.')

        await user.click(config.getByRole('button', { name: 'Alterar ritmo' }))

        const rate = await screen.findByLabelText(RATE)
        expect(rate).toHaveFocus()
        // O nome confirmado pelo servidor do teste (FILE_CAMPAIGN), não um campo zerado.
        expect(screen.getByLabelText('Nome')).toHaveValue('Bodytech')
        expect(screen.getByText(/4 linhas no total/)).toBeInTheDocument()

        await user.type(rate, '3')
        await user.click(screen.getByRole('button', { name: 'Continuar' }))

        // O relatório e o mapeamento continuam: a lista não mudou.
        const panel = within(await report())
        expect(panel.getByText('Prontos para envio').closest('div')).toHaveTextContent('2')
        expect(screen.getByRole('combobox', { name: 'Template da campanha' })).toHaveTextContent('oferta_produto')
        await user.click(continueButton())

        const updated = within(await screen.findByRole('region', { name: 'Configuração de envio' }))
        expect(await updated.findByText('3 msg/s')).toBeInTheDocument()
        expect(updated.getByRole('button', { name: 'Confirmar estes valores' })).toBeInTheDocument()
        expect(updated.queryByText('Configuração revisada.')).not.toBeInTheDocument()
      })

      it('Alterar o desfecho dos botões volta à seção Botões com as escolhas mantidas', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        const config = within(await openReviewScreen(user))

        await user.click(config.getByRole('button', { name: 'Alterar desfecho dos botões' }))

        const buttons = await screen.findByRole('region', { name: 'Botões' })
        await waitFor(() => expect(buttons.parentElement).toHaveFocus())
        expect(within(buttons).getByRole('combobox', { name: 'Botão 2: Parar promoções' })).toHaveTextContent('Opt-out')
        expect(within(await report()).queryByText('Relatório desatualizado')).not.toBeInTheDocument()
        expect(continueButton()).toBeEnabled()
      })

      it('Alterar mensagem volta à seção Mensagem com o template escolhido', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        await openReviewScreen(user)

        await user.click(await screen.findByRole('button', { name: 'Alterar mensagem' }))

        const message = await screen.findByRole('region', { name: 'Mensagem' })
        await waitFor(() => expect(message.parentElement).toHaveFocus())
        expect(within(message).getByRole('combobox', { name: 'Template da campanha' })).toHaveTextContent(
          'oferta_produto',
        )
      })

      it('Alterar o teto leva ao campo do teto na Tela 1', async () => {
        stubCampaignFlow()
        const user = userEvent.setup()
        const config = within(await openReviewScreen(user))

        await user.click(config.getByRole('button', { name: 'Alterar teto de orçamento' }))

        expect(await screen.findByLabelText('Teto de orçamento (US$)')).toHaveFocus()
      })
    })

    describe('Tela 3', () => {
      async function openReview(user: User) {
        await readyToValidate(user)
        await validate(user)
        await report()
        await user.click(continueButton())
        return screen.findByRole('region', { name: 'Preview por destinatário' })
      }

      it('navega entre destinatários e não dispara', async () => {
        const fetchMock = stubCampaignFlow(undefined, { valid: 2 })
        const user = userEvent.setup()
        const region = within(await openReview(user))

        expect(await region.findByText('Mensagem 0')).toBeInTheDocument()
        expect(region.getByText('1 de 2')).toBeInTheDocument()
        expect(region.getByText('5521*****4101')).toBeInTheDocument()
        expect(region.getByText(/Parâmetro ajustado/)).toBeInTheDocument()
        expect(region.getByRole('button', { name: 'Destinatário anterior' })).toBeDisabled()

        await user.click(region.getByRole('button', { name: 'Próximo destinatário' }))

        expect(await region.findByText('Mensagem 1')).toBeInTheDocument()
        expect(region.getByRole('button', { name: 'Próximo destinatário' })).toBeDisabled()
        const paths = fetchMock.mock.calls.map(([input]) => new URL(String(input)).pathname)
        expect(paths.some((path) => path.endsWith('/start'))).toBe(false)
      })

      it('mostra 5 aleatórios sem repetir', async () => {
        stubCampaignFlow(undefined, { valid: 8 })
        const user = userEvent.setup()
        const region = within(await openReview(user))

        await user.click(region.getByRole('button', { name: 'Ver 5 aleatórios' }))

        await waitFor(() => expect(region.getAllByText(/^Mensagem \d$/)).toHaveLength(5))
        const bodies = region.getAllByText(/^Mensagem \d$/).map((node) => node.textContent)
        expect(new Set(bodies).size).toBe(5)
      })

      it('com poucos válidos, mostra todos', async () => {
        stubCampaignFlow(undefined, { valid: 2 })
        const user = userEvent.setup()
        const region = within(await openReview(user))

        await user.click(region.getByRole('button', { name: 'Ver 5 aleatórios' }))

        await waitFor(() => expect(region.getAllByText(/^Mensagem \d$/)).toHaveLength(2))
      })

      it('prévia indisponível não derruba a tela', async () => {
        stubCampaignFlow(undefined, {
          preview: () =>
            json({ error: { code: 'preview_unavailable', message: 'Prévia indisponível.' } }, 422),
        })
        const user = userEvent.setup()
        const region = within(await openReview(user))

        expect(await region.findByText('Prévia indisponível.')).toBeInTheDocument()
        expect(screen.getByRole('button', { name: 'Voltar' })).toBeEnabled()
      })

      it('destinatário que saiu da lista avisa em vez de quebrar', async () => {
        stubCampaignFlow(undefined, {
          preview: () =>
            json({ error: { code: 'recipient_not_found', message: 'Não encontrado.' } }, 404),
        })
        const user = userEvent.setup()
        const region = within(await openReview(user))

        expect(await region.findByText(/não está mais na lista/)).toBeInTheDocument()
      })

      it('lista menor depois de revalidar não deixa o índice fora do intervalo', async () => {
        stubCampaignFlow()
        const { rerender } = render(<Harness total={3} />)
        const user = userEvent.setup()
        await user.click(await screen.findByRole('button', { name: 'Próximo destinatário' }))
        await user.click(screen.getByRole('button', { name: 'Próximo destinatário' }))
        expect(await screen.findByText('3 de 3')).toBeInTheDocument()

        rerender(<Harness total={2} />)

        expect(await screen.findByText('2 de 2')).toBeInTheDocument()
        expect(await screen.findByText('Mensagem 1')).toBeInTheDocument()
      })

      it('preview fora do formato avisa em vez de quebrar', async () => {
        stubCampaignFlow(undefined, {
          preview: (index) => json({ ...recipientPreview(index), preview: { body: 1 } }),
        })
        const user = userEvent.setup()
        const region = within(await openReview(user))

        expect(await region.findByText(/Não foi possível exibir a prévia/)).toBeInTheDocument()
      })

      it('retomar depois de recarregar abre a revisão e, ao voltar, pede o arquivo', async () => {
        saveWizard(USER.id, {
          ...initialWizardState(),
          campaignId: 7,
          lastUpload: { signature: null, result: { ...UPLOAD, sample_invalid: [] } },
          reviewedRecipientsVersion: UPLOAD.recipients_version,
        })
        stubCampaignFlow()
        const user = userEvent.setup()
        renderPage()

        await user.click(await screen.findByRole('button', { name: 'Retomar campanha' }))

        expect(await screen.findByText('Mensagem 0')).toBeInTheDocument()

        await user.click(screen.getByRole('button', { name: 'Voltar' }))

        expect(await screen.findByText('Escolha o arquivo de novo')).toBeInTheDocument()
        const panel = within(await report())
        expect(panel.getByText(/não ficam salvos neste navegador/)).toBeInTheDocument()
        expect(continueButton()).toBeEnabled()
      })

      describe('versões revisadas', () => {
        const WINDOW = { send_window_start: '10:00:00', send_window_end: '18:00:00' }
        const configButton = () => screen.findByRole('button', { name: 'Confirmar estes valores' })
        const stored = () => loadWizard(USER.id)
        const OUTCOMES = { button_outcomes: { '0': 'interest', '1': 'opt_out' } }
        const keepButton = () => screen.findByRole('button', { name: 'Manter minha alteração' })
        const patches = (fetchMock: ReturnType<typeof stubApi>) =>
          fetchMock.mock.calls.filter(([, init]) => init?.method === 'PATCH')
        const lastPatch = (fetchMock: ReturnType<typeof stubApi>) =>
          JSON.parse(String(patches(fetchMock).at(-1)?.[1]?.body)) as unknown
        const focusWindow = () =>
          act(() => {
            focusManager.setFocused(false)
            focusManager.setFocused(true)
          })

        afterEach(() => focusManager.setFocused(undefined))

        function stubServer(options: Parameters<typeof stubCampaignFlow>[1] = {}) {
          // Já com a sugestão da Tela 2: gravá-la não muda nada e a versão continua em 0.
          const server = { current: { ...FILE_CAMPAIGN, ...OUTCOMES } as Record<string, unknown> }
          const fetchMock = stubCampaignFlow(undefined, {
            store: server,
            upload: () => json({ ...UPLOAD, recipients_version: server.current.recipients_version }),
            start: (body) => startCampaign(server, body),
            ...options,
          })
          return { server, fetchMock }
        }

        async function approved(user: User) {
          await openReview(user)
          await user.click(await configButton())
          await screen.findByText('Configuração revisada.')
        }

        async function reload(user: User) {
          cleanup()
          renderPage()
          await user.click(await screen.findByRole('button', { name: 'Retomar campanha' }))
        }

        it('abrir a Tela 3 não aprova: a confirmação é um clique e não escreve na API', async () => {
          const { fetchMock } = stubServer()
          const user = userEvent.setup()
          await openReview(user)
          const before = writes(fetchMock).length

          expect(await configButton()).toBeEnabled()
          expect(stored()?.reviewedConfigVersion).toBeNull()

          await user.click(await configButton())

          await screen.findByText('Configuração revisada.')
          await waitFor(() => expect(stored()?.reviewedConfigVersion).toBe(0))
          expect(stored()?.reviewedRecipientsVersion).toBe(UPLOAD.recipients_version)
          expect(writes(fetchMock)).toHaveLength(before)
        })

        it('refetch por foco sem mudança mantém a aprovação', async () => {
          const { fetchMock } = stubServer()
          const user = userEvent.setup()
          await approved(user)
          const reads = fetchMock.mock.calls.length

          focusWindow()

          await waitFor(() => expect(fetchMock.mock.calls.length).toBeGreaterThan(reads))
          expect(screen.getByText('Configuração revisada.')).toBeInTheDocument()
          expect(stored()).toMatchObject({ reviewedRecipientsVersion: 2, reviewedConfigVersion: 0 })
        })

        it('configuração mudada em outra aba: mostra os valores e exige confirmar de novo', async () => {
          const { server } = stubServer()
          const user = userEvent.setup()
          await approved(user)

          server.current = { ...FILE_CAMPAIGN, ...WINDOW, config_version: 1, rate_per_second: '7.50' }
          focusWindow()

          expect(await screen.findByText('A configuração mudou depois da sua revisão')).toBeInTheDocument()
          const panel = within(screen.getByRole('region', { name: 'Configuração de envio' }))
          expect(panel.getByText('7,5 msg/s')).toBeInTheDocument()
          expect(panel.getByText('10:00 às 18:00')).toBeInTheDocument()
          expect(screen.queryByText('Configuração revisada.')).not.toBeInTheDocument()
          expect(stored()?.reviewedConfigVersion).toBe(0)

          await user.click(await configButton())

          await screen.findByText('Configuração revisada.')
          await waitFor(() => expect(stored()?.reviewedConfigVersion).toBe(1))
          expect(stored()?.savedDetails).toMatchObject({ ratePerSecond: '7.5', windowStart: '10:00' })
        })

        it('lista mudada em outra aba: invalida o relatório, volta à Tela 2 e exige validar', async () => {
          const { server, fetchMock } = stubServer()
          const user = userEvent.setup()
          await approved(user)

          server.current = { ...FILE_CAMPAIGN, recipients_version: 3 }
          focusWindow()

          expect(await screen.findByText('A lista de destinatários mudou')).toBeInTheDocument()
          expect(screen.getByText('Relatório desatualizado')).toBeInTheDocument()
          expect(screen.queryByRole('region', { name: 'Preview por destinatário' })).not.toBeInTheDocument()
          expect(continueButton()).toBeDisabled()
          expect(screen.getByRole('combobox', { name: 'Template da campanha' })).toHaveTextContent('oferta_produto')
          await waitFor(() => expect(stored()?.lastUpload?.signature).toBe(STALE_UPLOAD))
          expect(stored()?.reviewedRecipientsVersion).toBe(UPLOAD.recipients_version)

          fetchMock.mockClear()
          await validate(user)

          expect(posts(fetchMock, '/campaigns/7/recipients')).toHaveLength(1)
          await waitFor(() => expect(continueButton()).toBeEnabled())
          await waitFor(() => expect(stored()?.reviewedRecipientsVersion).toBe(3))
        })

        it('alterar o ritmo na Tela 1 mantém o que foi preenchido e pede nova confirmação', async () => {
          const { server, fetchMock } = stubServer()
          const implementation = fetchMock.getMockImplementation() as typeof fetch
          fetchMock.mockImplementation(async (input, init) => {
            if (init?.method !== 'PATCH' || new URL(String(input)).pathname !== '/campaigns/7') {
              return implementation(input, init)
            }
            const body = JSON.parse(String(init.body)) as Record<string, unknown>
            const changed = 'rate_per_second' in body
            server.current = {
              ...server.current,
              ...body,
              ...(changed ? { rate_per_second: '3.00', config_version: 1 } : {}),
            }
            return json(server.current)
          })
          const user = userEvent.setup()
          await approved(user)

          await user.click(screen.getByRole('button', { name: 'Voltar' }))
          await user.click(await screen.findByRole('button', { name: 'Voltar' }))
          await user.type(await screen.findByLabelText('Ritmo (mensagens por segundo)'), '3')
          await waitFor(() => expect(stored()?.reviewedConfigVersion).toBeNull())
          await user.click(screen.getByRole('button', { name: 'Continuar' }))

          await screen.findByRole('region', { name: 'Mapeamento e validação' })
          await user.click(await screen.findByRole('button', { name: 'Continuar para a revisão' }))

          expect(await configButton()).toBeInTheDocument()
          expect(screen.getByText('3 msg/s')).toBeInTheDocument()
          expect(stored()?.reviewedConfigVersion).toBeNull()
          expect(posts(fetchMock, '/campaigns')).toHaveLength(1)
        })

        it('outra aba muda a configuração: a Tela 1 não grava por cima sem mostrar', async () => {
          const { server, fetchMock } = stubServer()
          const user = userEvent.setup()
          await approved(user)
          await user.click(screen.getByRole('button', { name: 'Voltar' }))
          await user.click(await screen.findByRole('button', { name: 'Voltar' }))
          await user.type(await screen.findByLabelText('Teto de orçamento (US$)'), '30')

          server.current = { ...FILE_CAMPAIGN, ...OUTCOMES, config_version: 2, rate_per_second: '9.00' }
          focusWindow()

          expect(await screen.findByText('A configuração da campanha mudou fora desta tela')).toBeInTheDocument()
          expect(screen.getByRole('button', { name: 'Continuar' })).toBeDisabled()

          const current = within(screen.getByRole('group', { name: 'Valores atuais' }))
          const mine = within(screen.getByRole('group', { name: 'Sua alteração' }))
          expect(current.getByText('9 msg/s')).toBeInTheDocument()
          expect(current.getByText('Sem teto')).toBeInTheDocument()
          expect(mine.getByText('US$ 30,00')).toBeInTheDocument()

          const before = patches(fetchMock).length
          await user.click(screen.getByRole('button', { name: 'Usar os valores atuais' }))

          expect(screen.getByLabelText('Ritmo (mensagens por segundo)')).toHaveValue('9')
          expect(screen.getByLabelText('Teto de orçamento (US$)')).toHaveValue('')
          expect(screen.queryByText('A configuração da campanha mudou fora desta tela')).not.toBeInTheDocument()
          await user.click(screen.getByRole('button', { name: 'Continuar' }))

          await screen.findByRole('region', { name: 'Mapeamento e validação' })
          expect(patches(fetchMock)).toHaveLength(before)
          expect(stored()?.reviewedConfigVersion).toBeNull()
          expect(posts(fetchMock, '/campaigns')).toHaveLength(1)
        })

        it('manter a alteração na Tela 1 grava com a versão atual, sem perder o que está lá', async () => {
          const { server, fetchMock } = stubServer()
          const user = userEvent.setup()
          await approved(user)
          await user.click(screen.getByRole('button', { name: 'Voltar' }))
          await user.click(await screen.findByRole('button', { name: 'Voltar' }))
          await user.type(await screen.findByLabelText('Teto de orçamento (US$)'), '30')
          server.current = { ...FILE_CAMPAIGN, ...OUTCOMES, config_version: 3, rate_per_second: '9.00' }
          focusWindow()

          await keepButton()
          const mine = within(screen.getByRole('group', { name: 'Sua alteração' }))
          expect(mine.getByText('US$ 30,00')).toBeInTheDocument()
          expect(mine.getByText('9 msg/s')).toBeInTheDocument()

          await user.click(await keepButton())

          await waitFor(() => expect(server.current.budget_cap_usd).toBe('30'))
          expect(lastPatch(fetchMock)).toEqual({ budget_cap_usd: '30', expected_config_version: 3 })
          expect(server.current).toMatchObject({ rate_per_second: '9.00', config_version: 4 })
          await waitFor(() => expect(stored()?.baseConfigVersion).toBe(4))
          expect(stored()?.reviewedConfigVersion).toBeNull()
          expect(screen.getByLabelText('Ritmo (mensagens por segundo)')).toHaveValue('9')
          expect(screen.getByRole('button', { name: 'Continuar' })).toBeEnabled()
        })

        it('Tela 1 grava com a base, e o 409 mostra os valores novos sem perder o digitado', async () => {
          const { server, fetchMock } = stubServer()
          const user = userEvent.setup()
          await approved(user)
          const base = server.current.config_version
          await user.click(screen.getByRole('button', { name: 'Voltar' }))
          await user.click(await screen.findByRole('button', { name: 'Voltar' }))
          await user.type(await screen.findByLabelText('Teto de orçamento (US$)'), '30')
          server.current = { ...server.current, config_version: 7, rate_per_second: '9.00' }

          await user.click(screen.getByRole('button', { name: 'Continuar' }))

          expect(await screen.findByText('A configuração da campanha mudou fora desta tela')).toBeInTheDocument()
          expect(lastPatch(fetchMock)).toEqual({ budget_cap_usd: '30', expected_config_version: base })
          expect(server.current).toMatchObject({ rate_per_second: '9.00', budget_cap_usd: null })
          expect(screen.getByLabelText('Teto de orçamento (US$)')).toHaveValue('30')
          expect(screen.queryByText('A configuração mudou.')).not.toBeInTheDocument()
          expect(screen.getByRole('region', { name: 'Campanha e arquivo' })).toBeInTheDocument()
        })

        it('nome não leva versão nem move a base, mesmo que outra aba tenha mudado a configuração', async () => {
          const { server, fetchMock } = stubServer()
          const user = userEvent.setup()
          await approved(user)
          const base = stored()?.baseConfigVersion
          await user.click(screen.getByRole('button', { name: 'Voltar' }))
          await user.click(await screen.findByRole('button', { name: 'Voltar' }))
          await user.type(await screen.findByLabelText('Nome'), ' novo')
          server.current = { ...server.current, config_version: 5, rate_per_second: '9.00' }
          await user.click(screen.getByRole('button', { name: 'Continuar' }))
          await screen.findByRole('region', { name: 'Mapeamento e validação' })

          expect(lastPatch(fetchMock)).toEqual({ name: expect.stringContaining(' novo') as string })
          expect(await screen.findByText('A configuração da campanha mudou fora desta tela')).toBeInTheDocument()
          expect(stored()?.baseConfigVersion).toBe(base)
        })

        it('GET atrasado não vira a versão do PATCH seguinte', async () => {
          const { server, fetchMock } = stubServer()
          const user = userEvent.setup()
          await approved(user)
          const late = { ...server.current }
          const implementation = fetchMock.getMockImplementation() as typeof fetch
          fetchMock.mockImplementation(async (input, init) =>
            new URL(String(input)).pathname === '/campaigns/7' && init?.method !== 'PATCH'
              ? json({ ...late, counts: { draft: 2 } })
              : implementation(input, init),
          )
          await user.click(screen.getByRole('button', { name: 'Voltar' }))
          await user.click(await screen.findByRole('button', { name: 'Voltar' }))
          await user.type(await screen.findByLabelText('Teto de orçamento (US$)'), '30')
          await user.click(screen.getByRole('button', { name: 'Continuar' }))
          await screen.findByRole('region', { name: 'Mapeamento e validação' })
          await user.click(await screen.findByRole('button', { name: 'Voltar' }))
          await user.type(await screen.findByLabelText('Ritmo (mensagens por segundo)'), '3')

          await user.click(screen.getByRole('button', { name: 'Continuar' }))

          await screen.findByRole('region', { name: 'Mapeamento e validação' })
          expect(lastPatch(fetchMock)).toEqual({ rate_per_second: '3', expected_config_version: 1 })
          expect(server.current.config_version).toBe(2)
        })

        it('rascunho sem base na Tela 3 pede confirmação, mesmo com revisão guardada', async () => {
          stubServer()
          saveWizard(USER.id, {
            ...initialWizardState(),
            campaignId: 7,
            details: { ...initialWizardState().details, name: 'Bodytech' },
            savedDetails: { ...initialWizardState().details, name: 'Bodytech' },
            lastUpload: { signature: null, result: { ...UPLOAD, sample_invalid: [] } },
            reviewedRecipientsVersion: UPLOAD.recipients_version,
            reviewedConfigVersion: 0,
          })
          const user = userEvent.setup()
          renderPage()
          await user.click(await screen.findByRole('button', { name: 'Retomar campanha' }))

          expect(await configButton()).toBeInTheDocument()
          expect(screen.queryByText('Configuração revisada.')).not.toBeInTheDocument()

          await user.click(await configButton())

          await screen.findByText('Configuração revisada.')
          await waitFor(() => expect(stored()?.baseConfigVersion).toBe(0))
        })

        describe('desfechos dos botões', () => {
          const stale = (server: { current: Record<string, unknown> }, outcomes: object, version = 5) => {
            server.current = { ...server.current, button_outcomes: outcomes, config_version: version }
          }
          const backToMapping = async (user: User) => {
            await user.click(screen.getByRole('button', { name: 'Voltar' }))
            await screen.findByRole('region', { name: 'Mapeamento e validação' })
          }
          const secondButton = 'Botão 2: Parar promoções'

          it('A: revalidar depois de outra aba alterar não envia PATCH e exige revisão', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)
            await backToMapping(user)
            stale(server, { '0': 'rejection', '1': 'opt_out' })
            focusWindow()
            await screen.findByText('A configuração da campanha mudou fora desta tela')
            const before = patches(fetchMock).length
            expect(screen.queryByRole('button', { name: 'Manter minha alteração' })).not.toBeInTheDocument()
            const uploadsBefore = uploads(fetchMock).length

            await validate(user)

            await waitFor(() => expect(uploads(fetchMock)).toHaveLength(uploadsBefore + 1))
            expect(patches(fetchMock)).toHaveLength(before)
            expect(server.current.button_outcomes).toEqual({ '0': 'rejection', '1': 'opt_out' })
            await user.click(await screen.findByRole('button', { name: 'Usar os valores atuais' }))
            await user.click(continueButton())
            await configButton()
            expect(screen.getByText('A configuração mudou depois da sua revisão')).toBeInTheDocument()
            expect(screen.queryByText('Configuração revisada.')).not.toBeInTheDocument()
            expect(patches(fetchMock)).toHaveLength(before)
          })

          it('revalidar sem mudar os botões não envia PATCH', async () => {
            const { fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)
            await backToMapping(user)
            const before = patches(fetchMock).length

            await validate(user)

            await waitFor(() => expect(uploads(fetchMock)).toHaveLength(2))
            expect(patches(fetchMock)).toHaveLength(before)
          })

          it('B: alteração intencional é gravada com a base e invalida a confirmação', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)
            await backToMapping(user)
            const base = server.current.config_version as number

            await chooseOption(user, secondButton, 'Outro')
            await waitFor(() => expect(stored()?.reviewedConfigVersion).toBeNull())
            await validate(user)

            await waitFor(() => expect(uploads(fetchMock)).toHaveLength(2))
            expect(lastPatch(fetchMock)).toEqual({
              button_outcomes: { '0': 'interest', '1': 'other' },
              expected_config_version: base,
            })
            expect(server.current.config_version).toBe(base + 1)
            await waitFor(() => expect(stored()?.baseConfigVersion).toBe(base + 1))
            await waitFor(() => expect(continueButton()).toBeEnabled())
            await user.click(continueButton())
            expect(await configButton()).toBeInTheDocument()
            expect(screen.queryByText('Configuração revisada.')).not.toBeInTheDocument()
          })

          it('C: concorrência real não sobrescreve, não envia o arquivo e guarda a alteração', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)
            await backToMapping(user)
            await chooseOption(user, secondButton, 'Outro')
            const remote = { '0': 'rejection', '1': 'opt_out' }
            stale(server, remote)

            await validate(user)

            expect(await keepButton()).toBeEnabled()
            expect(uploads(fetchMock)).toHaveLength(1)
            expect(server.current).toMatchObject({ button_outcomes: remote, config_version: 5 })
            expect(screen.getByRole('combobox', { name: secondButton })).toHaveTextContent('Outro')
            expect(stored()?.lastUpload).not.toBeNull()
            expect(screen.queryByText('Não foi possível validar')).not.toBeInTheDocument()
            expect(within(screen.getByRole('group', { name: 'Valores atuais' })).getByText(/Botão 1: Rejeição/)).toBeInTheDocument()
            expect(within(screen.getByRole('group', { name: 'Sua alteração' })).getByText(/Botão 2: Outro/)).toBeInTheDocument()
            expect(validateButton()).toBeDisabled()
          })

          it('E: 409 no PATCH antes do upload não marca falha de validação nos destinatários', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)
            await backToMapping(user)
            await chooseOption(user, secondButton, 'Outro')
            stale(server, { '0': 'rejection', '1': 'opt_out' })

            await validate(user)

            expect(await keepButton()).toBeEnabled()
            expect(uploads(fetchMock)).toHaveLength(1)
            expect(stored()?.lastUpload).not.toBeNull()
            expect(stored()?.lastUpload?.retryFailed).toBeUndefined()
            expect(screen.queryByText('Validação anterior, só para consulta')).not.toBeInTheDocument()
            expect(screen.queryByText('A última validação falhou. Valide de novo para continuar.')).not.toBeInTheDocument()
          })

          it('D: Opt-out de outra aba só some por decisão explícita', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)
            await backToMapping(user)
            await chooseOption(user, 'Botão 1: Tenho interesse', 'Rejeição')
            const manual = { '0': 'opt_out', '1': 'opt_out' }
            stale(server, manual)
            focusWindow()

            expect(await keepButton()).toBeEnabled()
            await user.click(confirmation())
            expect(validateButton()).toBeDisabled()
            expect(server.current.button_outcomes).toEqual(manual)

            const before = patches(fetchMock).length
            await user.click(screen.getByRole('button', { name: 'Usar os valores atuais' }))

            expect(screen.getByRole('combobox', { name: 'Botão 1: Tenho interesse' })).toHaveTextContent('Opt-out')
            expect(patches(fetchMock)).toHaveLength(before)
            await user.click(validateButton())
            await waitFor(() => expect(uploads(fetchMock)).toHaveLength(2))
            expect(patches(fetchMock)).toHaveLength(before)
            expect(server.current.button_outcomes).toEqual(manual)
          })

          it('manter grava com a versão exibida e deixa a revisão por fazer', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)
            await backToMapping(user)
            await chooseOption(user, secondButton, 'Outro')
            stale(server, { '0': 'rejection', '1': 'opt_out' })
            focusWindow()

            await user.click(await keepButton())

            await waitFor(() => expect(server.current.config_version).toBe(6))
            expect(lastPatch(fetchMock)).toEqual({
              button_outcomes: { '0': 'interest', '1': 'other' },
              expected_config_version: 5,
            })
            await waitFor(() => expect(stored()).toMatchObject({ baseConfigVersion: 6, reviewedConfigVersion: null }))
            expect(screen.queryByText('A configuração da campanha mudou fora desta tela')).not.toBeInTheDocument()
          })

          it('segunda alteração durante a resolução: novo 409, novos valores, nova decisão', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)
            await backToMapping(user)
            await chooseOption(user, secondButton, 'Outro')
            stale(server, { '0': 'rejection', '1': 'opt_out' })
            focusWindow()
            const keep = await keepButton()
            stale(server, { '0': 'photos', '1': 'opt_out' }, 6)

            await user.click(keep)

            const current = within(await screen.findByRole('group', { name: 'Valores atuais' }))
            expect(await current.findByText(/Botão 1: Fotos/)).toBeInTheDocument()
            expect(lastPatch(fetchMock)).toMatchObject({ expected_config_version: 5 })
            expect(server.current).toMatchObject({ config_version: 6 })
            expect(screen.getByRole('combobox', { name: secondButton })).toHaveTextContent('Outro')

            await user.click(await keepButton())

            await waitFor(() => expect(server.current.config_version).toBe(7))
            expect(lastPatch(fetchMock)).toMatchObject({ expected_config_version: 6 })
          })

          it('409 sem conseguir reler dá erro com nova tentativa e mantém a alteração', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)
            await backToMapping(user)
            await chooseOption(user, secondButton, 'Outro')
            stale(server, { '0': 'rejection' })
            const implementation = fetchMock.getMockImplementation() as typeof fetch
            fetchMock.mockImplementation(async (input, init) =>
              new URL(String(input)).pathname === '/campaigns/7' && init?.method !== 'PATCH'
                ? json({ error: { code: 'internal', message: 'Falhou.' } }, 500)
                : implementation(input, init),
            )

            await validate(user)

            expect(await screen.findByRole('button', { name: /Tentar/ })).toBeInTheDocument()
            expect(uploads(fetchMock)).toHaveLength(1)
            expect(stored()?.mapping.outcomes).toEqual({ '0': 'interest', '1': 'other' })
          })

          it('confirmar na Tela 3 passa a ser a base da próxima gravação', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)
            stale(server, { '0': 'rejection', '1': 'opt_out' })
            focusWindow()

            await user.click(await configButton())
            await screen.findByText('Configuração revisada.')
            await waitFor(() => expect(stored()).toMatchObject({ baseConfigVersion: 5, reviewedConfigVersion: 5 }))
            await backToMapping(user)
            await chooseOption(user, secondButton, 'Outro')
            await validate(user)

            await waitFor(() => expect(uploads(fetchMock)).toHaveLength(2))
            expect(lastPatch(fetchMock)).toEqual({
              button_outcomes: { '0': 'rejection', '1': 'other' },
              expected_config_version: 5,
            })
          })
        })

        describe('início da campanha', () => {
          const originalTz = process.env.TZ
          const NAME = 'Bodytech'
          const reviewButton = (name: string | RegExp = 'Revisar e disparar') =>
            screen.findByRole('button', { name })
          const scheduleInput = () => screen.getByLabelText('Data e hora em São Paulo')
          const starts = (fetchMock: ReturnType<typeof stubApi>) => posts(fetchMock, '/campaigns/7/start')
          const startBody = (fetchMock: ReturnType<typeof stubApi>) =>
            JSON.parse(String(starts(fetchMock)[0][1]?.body)) as unknown
          const pick = (value: string) => fireEvent.change(scheduleInput(), { target: { value } })

          afterEach(() => {
            process.env.TZ = originalTz
          })

          async function ready(user: User, name?: string | RegExp) {
            await approved(user)
            const button = await reviewButton(name)
            await waitFor(() => expect(button).toBeEnabled())
            return button
          }

          async function openDialog(user: User, name?: string | RegExp) {
            await user.click(await ready(user, name))
            return within(await screen.findByRole('dialog'))
          }

          async function typeName(user: User, dialog: ReturnType<typeof within>) {
            await user.type(dialog.getByLabelText(/Digite o nome da campanha/), NAME)
          }

          async function confirmStart(user: User) {
            const dialog = await openDialog(user)
            await typeName(user, dialog)
            const confirm = dialog.getByRole('button', { name: 'Disparar 2 mensagens' })
            await waitFor(() => expect(confirm).toBeEnabled())
            await user.click(confirm)
          }

          it('nada chama o start sem o clique na confirmação', async () => {
            const { fetchMock } = stubServer()
            const user = userEvent.setup()
            const dialog = await openDialog(user)

            expect(dialog.getByRole('button', { name: 'Disparar 2 mensagens' })).toBeDisabled()
            await user.click(dialog.getByRole('button', { name: 'Cancelar' }))

            await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
            expect(starts(fetchMock)).toEqual([])
            expect(stored()?.campaignId).toBe(7)
          })

          it('enquanto a conferência não termina, o nome digitado não libera a confirmação', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            const review = await ready(user)
            const implementation = fetchMock.getMockImplementation() as typeof fetch
            const held = deferred<Response>()
            fetchMock.mockImplementation(async (input, init) => {
              const read = new URL(String(input)).pathname === '/campaigns/7' && init?.method !== 'POST'
              return read ? (await held.promise).clone() : implementation(input, init)
            })

            await user.click(review)
            const dialog = within(await screen.findByRole('dialog'))
            await typeName(user, dialog)
            const confirm = dialog.getByRole('button', { name: 'Disparar 2 mensagens' })

            expect(confirm).toBeDisabled()
            await user.click(confirm)
            expect(starts(fetchMock)).toEqual([])

            held.resolve(json({ ...server.current, counts: { draft: 2 } }))
            await waitFor(() => expect(confirm).toBeEnabled())
            expect(starts(fetchMock)).toEqual([])
          })

          it('abrir foca o diálogo, sem rolar até o campo do nome', async () => {
            stubServer()
            const user = userEvent.setup()
            await openDialog(user)

            await waitFor(() => expect(screen.getByRole('dialog')).toHaveFocus())
            await user.tab()
            expect(screen.getByLabelText(/Digite o nome da campanha/)).toHaveFocus()
          })

          it('Esc fecha e devolve o foco ao botão de revisão', async () => {
            const { fetchMock } = stubServer()
            const user = userEvent.setup()
            await openDialog(user)

            await user.keyboard('{Escape}')

            await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
            await waitFor(() => expect(reviewButton()).resolves.toHaveFocus())
            expect(starts(fetchMock)).toEqual([])
          })

          it('recusa do start leva o foco ao aviso, não ao corpo da página', async () => {
            stubServer({ start: async () => refusal('campaign_config_changed', 409) })
            const user = userEvent.setup()

            await confirmStart(user)

            const notice = (await screen.findByText('A configuração de envio mudou')).closest('[tabindex="-1"]')
            await waitFor(() => expect(notice).toHaveFocus())
            await new Promise((done) => setTimeout(done, 10))
            expect(notice).toHaveFocus()
          })

          it('mostra o resumo completo antes de confirmar', async () => {
            const { server } = stubServer()
            const user = userEvent.setup()
            server.current = { ...server.current, name: NAME }
            const dialog = await openDialog(user)

            expect(dialog.getByText('SIMULAÇÃO — Nenhuma mensagem real será enviada.')).toBeInTheDocument()
            expect(dialog.getByText('oferta_produto (pt_BR)')).toBeInTheDocument()
            expect(dialog.getByText('Agora, ao confirmar')).toBeInTheDocument()
            expect(dialog.getByText(/US\$ 0,11, no máximo US\$ 0,13/)).toBeInTheDocument()
            expect(dialog.getByText(/Botão 2: Opt-out/)).toBeInTheDocument()
            expect(dialog.getAllByText('Padrão do sistema')).toHaveLength(2)
            expect(dialog.getByText('Sem teto')).toBeInTheDocument()
            expect(dialog.getByText(/não envia tudo de uma vez/)).toBeInTheDocument()
          })

          it('provedor real não mostra o aviso de simulação', async () => {
            const { server } = stubServer()
            server.current = { ...server.current, wa_provider: 'd360' }
            const user = userEvent.setup()
            const dialog = await openDialog(user)

            expect(dialog.queryByText(/SIMULAÇÃO/)).not.toBeInTheDocument()
          })

          it('enviar agora: manda as versões revisadas, sem horário, limpa a sessão e abre a campanha', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()

            await confirmStart(user)

            await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/campanhas/7'))
            expect(startBody(fetchMock)).toEqual({
              expected_recipients_version: UPLOAD.recipients_version,
              expected_config_version: 0,
            })
            expect(server.current.status).toBe('running')
            expect(loadWizard(USER.id)).toBeNull()
            expect(posts(fetchMock, '/campaigns')).toHaveLength(1)
          })

          it('agendar: manda ISO com offset explícito e mostra o horário de São Paulo', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)

            await user.click(screen.getByRole('radio', { name: 'Agendar início' }))
            pick('2030-07-01T09:00')
            await waitFor(async () => expect(await reviewButton('Revisar e agendar')).toBeEnabled())
            expect(screen.getByText(/Início em 01\/07\/2030, 09:00/)).toBeInTheDocument()
            await user.click(await reviewButton('Revisar e agendar'))
            const dialog = within(await screen.findByRole('dialog'))
            expect(dialog.getByRole('heading', { name: 'Agendar a campanha' })).toBeInTheDocument()
            await typeName(user, dialog)
            const confirm = dialog.getByRole('button', { name: 'Agendar 2 mensagens' })
            await waitFor(() => expect(confirm).toBeEnabled())
            await user.click(confirm)

            await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/campanhas/7'))
            expect(startBody(fetchMock)).toMatchObject({ scheduled_at: '2030-07-01T09:00:00-03:00' })
            expect(server.current.status).toBe('scheduled')
          })

          it.each(['Asia/Tokyo', 'America/New_York', 'UTC'])(
            'navegador em %s manda o mesmo horário de São Paulo',
            async (tz) => {
              process.env.TZ = tz
              const { fetchMock } = stubServer()
              const user = userEvent.setup()
              await approved(user)

              await user.click(screen.getByRole('radio', { name: 'Agendar início' }))
              pick('2030-07-01T23:30')
              await waitFor(async () => expect(await reviewButton('Revisar e agendar')).toBeEnabled())
              await user.click(await reviewButton('Revisar e agendar'))
              const dialog = within(await screen.findByRole('dialog'))
              await typeName(user, dialog)
              const confirm = dialog.getByRole('button', { name: 'Agendar 2 mensagens' })
              await waitFor(() => expect(confirm).toBeEnabled())
              await user.click(confirm)

              await waitFor(() => expect(starts(fetchMock)).toHaveLength(1))
              expect(startBody(fetchMock)).toMatchObject({ scheduled_at: '2030-07-01T23:30:00-03:00' })
            },
          )

          it.each([
            ['no passado', '2020-01-01T10:00', 'já passou'],
            ['inexistente', '2018-11-04T00:30', 'não existe'],
            ['repetido', '2019-02-16T23:30', 'duas vezes'],
          ])('horário %s: explica no campo e não deixa seguir', async (_, value, message) => {
            const { fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)

            await user.click(screen.getByRole('radio', { name: 'Agendar início' }))
            pick(value)

            expect(await screen.findByRole('alert')).toHaveTextContent(message)
            expect(scheduleInput()).toHaveAttribute('aria-invalid', 'true')
            expect(await reviewButton('Revisar e agendar')).toBeDisabled()
            expect(starts(fetchMock)).toEqual([])
          })

          it('avisa quando o horário cai fora da janela, sem bloquear', async () => {
            const { server } = stubServer()
            const user = userEvent.setup()
            await approved(user)
            server.current = { ...server.current, ...WINDOW, config_version: 1 }
            focusWindow()
            await user.click(await configButton())

            await user.click(screen.getByRole('radio', { name: 'Agendar início' }))
            pick('2030-07-01T20:00')

            expect(await screen.findByText(/fora da janela de envio \(10:00 às 18:00\)/)).toBeInTheDocument()
            await waitFor(async () => expect(await reviewButton('Revisar e agendar')).toBeEnabled())
          })

          it('configuração mudada com o diálogo aberto trava a confirmação', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            const dialog = await openDialog(user)
            await typeName(user, dialog)

            server.current = { ...server.current, config_version: 3 }
            focusWindow()

            expect(await dialog.findByText('Confirme a configuração de envio para continuar.')).toBeInTheDocument()
            expect(dialog.getByRole('button', { name: /mensage/ })).toBeDisabled()
            await user.keyboard('{Enter}')
            expect(starts(fetchMock)).toEqual([])
          })

          it('configuração mudada antes de abrir: a conferência ao abrir também trava', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            const button = await ready(user)
            server.current = { ...server.current, config_version: 3 }

            await user.click(button)

            const dialog = within(await screen.findByRole('dialog'))
            expect(await dialog.findByText('Confirme a configuração de envio para continuar.')).toBeInTheDocument()
            expect(starts(fetchMock)).toEqual([])
          })

          it('lista mudada com o diálogo aberto volta a exigir validação', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            await openDialog(user)

            server.current = { ...server.current, recipients_version: 9 }
            focusWindow()

            expect(await screen.findByText('A lista de destinatários mudou')).toBeInTheDocument()
            await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
            expect(screen.getByRole('region', { name: 'Mapeamento e validação' })).toBeInTheDocument()
            expect(starts(fetchMock)).toEqual([])
          })

          it('refetch não troca as versões enviadas: start com versão revisada antiga é impossível', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            await ready(user)

            server.current = { ...server.current, config_version: 1 }
            focusWindow()

            await configButton()
            expect(stored()?.reviewedConfigVersion).toBe(0)
            expect(await reviewButton()).toBeDisabled()
            expect(starts(fetchMock)).toEqual([])
          })

          it('estimativa de outra versão some da tela e não libera o início', async () => {
            const answer = deferred<Response>()
            const estimate = vi.fn(async () => json(ESTIMATE))
            const { server } = stubServer({ estimate })
            const user = userEvent.setup()
            await approved(user)
            expect(await screen.findByText(/US\$ 0,11/)).toBeInTheDocument()

            estimate.mockImplementation(async () => (await answer.promise).clone())
            server.current = { ...server.current, config_version: 1 }
            focusWindow()
            await configButton()
            await user.click(await configButton())

            await waitFor(() => expect(screen.queryByText(/US\$ 0,11/)).not.toBeInTheDocument())
            expect(await screen.findByText('Calculando a estimativa…')).toBeInTheDocument()
            expect(await reviewButton()).toBeDisabled()

            answer.resolve(json({ ...ESTIMATE, cost_usd_expected: '0.22' }))
            expect(await screen.findByText(/US\$ 0,22/)).toBeInTheDocument()
          })

          it('resposta antiga da estimativa não ocupa o lugar da nova', async () => {
            const old = deferred<Response>()
            const estimate = vi.fn((): Promise<Response> => old.promise)
            const { server } = stubServer({ estimate })
            const user = userEvent.setup()
            await approved(user)

            estimate.mockImplementation(async () => json({ ...ESTIMATE, cost_usd_expected: '0.22' }))
            server.current = { ...server.current, config_version: 1 }
            focusWindow()
            await user.click(await configButton())
            expect(await screen.findByText(/US\$ 0,22/)).toBeInTheDocument()

            await act(async () => {
              old.resolve(json({ ...ESTIMATE, cost_usd_expected: '9.99' }))
              await old.promise
            })

            expect(screen.getByText(/US\$ 0,22/)).toBeInTheDocument()
            expect(screen.queryByText(/US\$ 9,99/)).not.toBeInTheDocument()
          })

          it('abrir o diálogo refaz a estimativa, e N vem da mais recente', async () => {
            const estimate = vi.fn(async () => json(ESTIMATE))
            stubServer({ estimate })
            const user = userEvent.setup()
            const button = await ready(user)
            const before = estimate.mock.calls.length
            estimate.mockImplementation(async () => json({ ...ESTIMATE, cost_usd_max: '0.77' }))

            await user.click(button)

            const dialog = within(await screen.findByRole('dialog'))
            expect(await dialog.findByText(/no máximo US\$ 0,77/)).toBeInTheDocument()
            expect(estimate.mock.calls.length).toBeGreaterThan(before)
          })

          it('estimativa indisponível não libera o início e deixa tentar de novo', async () => {
            const estimate = vi.fn(async () => json({ error: { code: 'internal_error', message: 'Falhou.' } }, 500))
            const { fetchMock } = stubServer({ estimate })
            const user = userEvent.setup()
            await approved(user)

            expect(await screen.findByText('A estimativa não está disponível.', {}, { timeout: 4000 })).toBeInTheDocument()
            expect(await reviewButton()).toBeDisabled()
            estimate.mockImplementation(async () => json(ESTIMATE))
            await user.click(within(screen.getByRole('region', { name: 'Estimativa de custo' })).getByRole('button', { name: /Tentar/ }))

            await waitFor(async () => expect(await reviewButton()).toBeEnabled())
            expect(starts(fetchMock)).toEqual([])
          })

          it('estimativa que falha ao abrir o diálogo não deixa confirmar', async () => {
            const estimate = vi.fn(async () => json(ESTIMATE))
            const { fetchMock } = stubServer({ estimate })
            const user = userEvent.setup()
            const button = await ready(user)
            estimate.mockImplementation(async () => json({ error: { code: 'internal_error', message: 'Falhou.' } }, 500))

            await user.click(button)

            const dialog = within(await screen.findByRole('dialog'))
            await typeName(user, dialog)
            expect(await dialog.findByText('Não é possível confirmar agora', {}, { timeout: 4000 })).toBeInTheDocument()
            expect(dialog.getByRole('button', { name: /mensage/ })).toBeDisabled()
            expect(starts(fetchMock)).toEqual([])
          })

          it('orçamento insuficiente mostra a relação com o teto e bloqueia', async () => {
            const { fetchMock } = stubServer({
              estimate: () => json({ ...ESTIMATE, budget_cap_usd: '0.05', budget_ok: false }),
            })
            const user = userEvent.setup()
            await approved(user)

            expect(await screen.findByText('O custo passa do teto de orçamento')).toBeInTheDocument()
            expect(screen.getByText(/O custo máximo estimado é US\$ 0,13 e o teto é US\$ 0,05/)).toBeInTheDocument()
            expect(await reviewButton()).toBeDisabled()
            await user.click(screen.getByRole('button', { name: 'Ajustar o teto' }))

            expect(await screen.findByLabelText('Teto de orçamento (US$)')).toBeInTheDocument()
            expect(starts(fetchMock)).toEqual([])
          })

          it('com teto, mostra que o custo cabe', async () => {
            stubServer({ estimate: () => json({ ...ESTIMATE, budget_cap_usd: '5.00' }) })
            const user = userEvent.setup()
            await approved(user)

            expect(await screen.findByText(/custo máximo estimado de US\$ 0,13 cabe no teto de US\$ 5,00/)).toBeInTheDocument()
          })

          it('avisa o estimado que não é o cobrado e os dias necessários', async () => {
            const messagingLimit = { ...ESTIMATE.messaging_limit, available_now: 0, days_needed: 3 }
            stubServer({ estimate: () => json({ ...ESTIMATE, messaging_limit: messagingLimit }) })
            const user = userEvent.setup()
            await approved(user)

            expect(await screen.findByText(/cerca de 3 dias/)).toBeInTheDocument()
            expect(screen.getByText(/não é o valor cobrado/)).toBeInTheDocument()
          })

          it('contagem divergente entre estimativa e validação bloqueia', async () => {
            stubServer({ estimate: () => json({ ...ESTIMATE, valid: 5 }) })
            const user = userEvent.setup()
            await approved(user)

            expect(await screen.findByText(/não confere com a validação/)).toBeInTheDocument()
            expect(await reviewButton()).toBeDisabled()
          })

          it('dois envios no mesmo instante, antes de a tela reagir, geram um único start', async () => {
            const answer = deferred<Response>()
            const start = vi.fn(() => answer.promise)
            stubServer({ start })
            const user = userEvent.setup()
            const dialog = await openDialog(user)
            await typeName(user, dialog)
            const confirm = dialog.getByRole('button', { name: 'Disparar 2 mensagens' })
            await waitFor(() => expect(confirm).toBeEnabled())
            const form = confirm.closest('form') as HTMLFormElement

            act(() => {
              fireEvent.submit(form)
              fireEvent.submit(form)
            })

            await waitFor(() => expect(start).toHaveBeenCalledTimes(1))
            answer.resolve(json({ ...FILE_CAMPAIGN, status: 'running' }))
            await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/campanhas/7'))
            expect(start).toHaveBeenCalledTimes(1)
          })

          it('o horário vence com o diálogo aberto: não chama o start e explica no campo', async () => {
            const start = vi.fn(async () => json(FILE_CAMPAIGN))
            stubServer({ start })
            vi.useFakeTimers({ toFake: ['Date'], now: new Date('2030-07-01T11:50:00Z') })
            try {
              const user = userEvent.setup()
              await approved(user)
              await user.click(screen.getByRole('radio', { name: 'Agendar início' }))
              pick('2030-07-01T09:00')
              await waitFor(async () => expect(await reviewButton('Revisar e agendar')).toBeEnabled())
              await user.click(await reviewButton('Revisar e agendar'))
              const dialog = within(await screen.findByRole('dialog'))
              await typeName(user, dialog)
              const confirm = dialog.getByRole('button', { name: 'Agendar 2 mensagens' })
              await waitFor(() => expect(confirm).toBeEnabled())

              vi.setSystemTime(new Date('2030-07-01T12:01:00Z'))
              await user.click(confirm)

              expect(await screen.findByRole('alert')).toHaveTextContent('já passou')
              expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
              expect(start).not.toHaveBeenCalled()
            } finally {
              vi.useRealTimers()
            }
          })

          it('duplo clique e Enter durante o envio geram um único start', async () => {
            const answer = deferred<Response>()
            const start = vi.fn(() => answer.promise)
            const { server } = stubServer({ start })
            const user = userEvent.setup()
            const dialog = await openDialog(user)
            await typeName(user, dialog)
            const confirm = dialog.getByRole('button', { name: 'Disparar 2 mensagens' })
            await waitFor(() => expect(confirm).toBeEnabled())

            await user.dblClick(confirm)
            await user.keyboard('{Enter}')
            await user.keyboard('{Escape}')

            expect(start).toHaveBeenCalledTimes(1)
            expect(screen.getByRole('dialog')).toBeInTheDocument()
            answer.resolve(json({ ...server.current, status: 'running' }))
            await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/campanhas/7'))
            expect(start).toHaveBeenCalledTimes(1)
          })

          it.each([
            ['rede', () => Promise.reject(new TypeError('Failed to fetch'))],
            ['500', async () => json({ error: { code: 'internal_error', message: 'Falhou.' } }, 500)],
          ])('falha ambígua (%s) com campanha em rascunho: não repete e só permite novo clique', async (_, fail) => {
            const start = vi.fn(fail)
            const { fetchMock } = stubServer({ start })
            const user = userEvent.setup()

            await confirmStart(user)

            expect(await screen.findByText('A campanha não foi iniciada')).toBeInTheDocument()
            expect(start).toHaveBeenCalledTimes(1)
            expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
            await waitFor(async () => expect(await reviewButton()).toBeEnabled())
            expect(start).toHaveBeenCalledTimes(1)
            expect(posts(fetchMock, '/campaigns')).toHaveLength(1)
            expect(stored()).toMatchObject({ campaignId: 7, reviewedConfigVersion: 0 })
          })

          it('falha ambígua com a campanha já iniciada: não repete e leva a ela', async () => {
            const { server, fetchMock } = stubServer({
              start: () => {
                server.current = { ...server.current, status: 'running' }
                return Promise.reject(new TypeError('Failed to fetch'))
              },
            })
            const user = userEvent.setup()

            await confirmStart(user)

            expect(await screen.findByRole('link', { name: 'Abrir a campanha' })).toHaveAttribute('href', '/campanhas/7')
            expect(screen.getByText(/já saiu de rascunho. Nada foi repetido/)).toBeInTheDocument()
            expect(starts(fetchMock)).toHaveLength(1)
            expect(posts(fetchMock, '/campaigns')).toHaveLength(1)
          })

          it('a conferência não aceita um GET que saiu antes do start', async () => {
            const { server, fetchMock } = stubServer({
              start: () => {
                server.current = { ...server.current, status: 'running' }
                return Promise.reject(new TypeError('Failed to fetch'))
              },
            })
            const user = userEvent.setup()
            const dialog = await openDialog(user)
            await typeName(user, dialog)
            const confirm = dialog.getByRole('button', { name: 'Disparar 2 mensagens' })
            await waitFor(() => expect(confirm).toBeEnabled())
            const implementation = fetchMock.getMockImplementation() as typeof fetch
            const before = deferred<Response>()
            let reads = 0
            fetchMock.mockImplementation(async (input, init) => {
              const read = new URL(String(input)).pathname === '/campaigns/7' && init?.method !== 'POST'
              if (read && (reads += 1) === 1) return (await before.promise).clone()
              return implementation(input, init)
            })
            const draft = json({ ...server.current, counts: { draft: 2 } })
            focusWindow()
            await waitFor(() => expect(reads).toBe(1))

            await user.click(confirm)

            expect(await screen.findByRole('link', { name: 'Abrir a campanha' })).toBeInTheDocument()
            before.resolve(draft)
            expect(screen.queryByText('A campanha não foi iniciada')).not.toBeInTheDocument()
          })

          it('falha ambígua sem conseguir conferir: trava até verificar', async () => {
            const { fetchMock } = stubServer({ start: () => Promise.reject(new TypeError('Failed to fetch')) })
            const implementation = fetchMock.getMockImplementation() as typeof fetch
            const user = userEvent.setup()
            const dialog = await openDialog(user)
            await typeName(user, dialog)
            const confirm = dialog.getByRole('button', { name: 'Disparar 2 mensagens' })
            await waitFor(() => expect(confirm).toBeEnabled())
            fetchMock.mockImplementation(async (input, init) =>
              new URL(String(input)).pathname === '/campaigns/7'
                ? Promise.reject(new TypeError('Failed to fetch'))
                : implementation(input, init),
            )

            await user.click(confirm)

            expect(await screen.findByText('Não foi possível conferir a campanha')).toBeInTheDocument()
            expect(await reviewButton()).toBeDisabled()
            expect(screen.getByRole('button', { name: 'Verificar de novo' })).toBeInTheDocument()
            expect(starts(fetchMock)).toHaveLength(1)
          })

          it('campaign_not_draft recupera o estado e oferece a campanha', async () => {
            const { fetchMock, server } = stubServer()
            const user = userEvent.setup()
            const dialog = await openDialog(user)
            await typeName(user, dialog)
            server.current = { ...server.current, status: 'running' }
            const confirm = dialog.getByRole('button', { name: 'Disparar 2 mensagens' })
            await waitFor(() => expect(confirm).toBeEnabled())

            await user.click(confirm)

            expect(await screen.findByText('Recusa: campaign_not_draft.')).toBeInTheDocument()
            expect(screen.getByRole('link', { name: 'Abrir a campanha' })).toBeInTheDocument()
            expect(posts(fetchMock, '/campaigns')).toHaveLength(1)
            expect(starts(fetchMock)).toHaveLength(1)
          })

          it.each([
            ['recipients_changed', 409, 'A lista de destinatários mudou', 'Mapeamento e validação'],
            ['template_changed', 409, 'Um template mudou depois da validação', 'Mapeamento e validação'],
            ['template_not_approved', 409, 'Um template não está mais aprovado', 'Mapeamento e validação'],
            ['template_category_unsupported', 409, 'A categoria de um template não pode ser enviada', 'Mapeamento e validação'],
            ['no_valid_recipients', 422, 'Nenhum destinatário válido', 'Mapeamento e validação'],
            ['budget_exceeded', 409, 'O custo passa do teto de orçamento', 'Campanha e arquivo'],
            ['campaign_config_changed', 409, 'A configuração de envio mudou', 'Revisão e disparo'],
            ['validation_error', 422, 'Não foi possível continuar', 'Revisão e disparo'],
          ])('%s leva à saída certa, sem repetir', async (code, status, title, region) => {
            const start = vi.fn(async () => refusal(code, status))
            stubServer({ start })
            const user = userEvent.setup()

            await confirmStart(user)

            expect(await screen.findByText(title)).toBeInTheDocument()
            expect(await screen.findByRole('region', { name: region })).toBeInTheDocument()
            expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
            expect(start).toHaveBeenCalledTimes(1)
          })

          it('campaign_config_changed exige confirmar de novo', async () => {
            stubServer({ start: async () => refusal('campaign_config_changed') })
            const user = userEvent.setup()

            await confirmStart(user)

            expect(await configButton()).toBeInTheDocument()
            expect(stored()?.reviewedConfigVersion).toBeNull()
            expect(await reviewButton()).toBeDisabled()
          })

          it('scheduled_in_past da API aparece no campo', async () => {
            const { fetchMock } = stubServer({ start: async () => refusal('scheduled_in_past', 422) })
            const user = userEvent.setup()
            await approved(user)
            await user.click(screen.getByRole('radio', { name: 'Agendar início' }))
            pick('2030-07-01T09:00')
            await waitFor(async () => expect(await reviewButton('Revisar e agendar')).toBeEnabled())
            await user.click(await reviewButton('Revisar e agendar'))
            const dialog = within(await screen.findByRole('dialog'))
            await typeName(user, dialog)
            const confirm = dialog.getByRole('button', { name: 'Agendar 2 mensagens' })
            await waitFor(() => expect(confirm).toBeEnabled())

            await user.click(confirm)

            expect(await screen.findByRole('alert')).toHaveTextContent('Recusa: scheduled_in_past.')
            expect(starts(fetchMock)).toHaveLength(1)

            pick('2030-07-01T09:05')
            await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument())
          })

          describe('horário recusado pela API', () => {
            const MESSAGE = 'Recusa: scheduled_in_past.'
            const schedulingButton = () => reviewButton('Revisar e agendar')

            /** O relógio da máquina pode estar atrasado: para ele, 09:00 ainda é futuro. */
            async function refused(user: User) {
              const start = vi.fn(async () => refusal('scheduled_in_past', 422))
              const stub = stubServer({ start })
              await approved(user)
              await user.click(screen.getByRole('radio', { name: 'Agendar início' }))
              pick('2030-07-01T09:00')
              await waitFor(async () => expect(await schedulingButton()).toBeEnabled())
              await user.click(await schedulingButton())
              const dialog = within(await screen.findByRole('dialog'))
              await typeName(user, dialog)
              const confirm = dialog.getByRole('button', { name: 'Agendar 2 mensagens' })
              await waitFor(() => expect(confirm).toBeEnabled())
              await user.click(confirm)
              expect(await screen.findByRole('alert')).toHaveTextContent(MESSAGE)
              await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
              return { ...stub, start }
            }

            it('preserva os dados, exige corrigir e não repete o start', async () => {
              const user = userEvent.setup()
              const { fetchMock } = await refused(user)

              expect(screen.getByRole('region', { name: 'Início da campanha' })).toBeInTheDocument()
              expect(scheduleInput()).toHaveValue('2030-07-01T09:00')
              expect(scheduleInput()).toHaveAttribute('aria-invalid', 'true')
              expect(scheduleInput()).toHaveFocus()
              expect(stored()?.reviewedConfigVersion).not.toBeNull()
              expect(await schedulingButton()).toBeDisabled()
              expect(starts(fetchMock)).toHaveLength(1)
            })

            it('horário igual ou anterior ao recusado continua bloqueado', async () => {
              const user = userEvent.setup()
              const { fetchMock } = await refused(user)

              for (const value of ['2030-07-01T09:05', '2030-07-01T09:00', '2030-07-01T08:59']) {
                pick(value)
                if (value === '2030-07-01T09:05') {
                  await waitFor(async () => expect(await schedulingButton()).toBeEnabled())
                  continue
                }
                expect(await screen.findByRole('alert')).toHaveTextContent('já passou')
                expect(await schedulingButton()).toBeDisabled()
              }
              expect(starts(fetchMock)).toHaveLength(1)
            })

            it('horário válido libera nova confirmação, com novo clique e nome digitado', async () => {
              const user = userEvent.setup()
              const { fetchMock, start, server } = await refused(user)
              start.mockImplementation(async () => {
                server.current = {
                  ...server.current,
                  status: 'scheduled',
                  scheduled_at: '2030-07-01T12:05:00+00:00',
                }
                return json(server.current)
              })

              pick('2030-07-01T09:05')
              await waitFor(async () => expect(await schedulingButton()).toBeEnabled())
              expect(starts(fetchMock)).toHaveLength(1)

              await user.click(await schedulingButton())
              const dialog = within(await screen.findByRole('dialog'))
              const confirm = dialog.getByRole('button', { name: 'Agendar 2 mensagens' })
              expect(confirm).toBeDisabled()
              await typeName(user, dialog)
              await waitFor(() => expect(confirm).toBeEnabled())
              await user.click(confirm)

              await waitFor(() => expect(starts(fetchMock)).toHaveLength(2))
              expect(JSON.parse(String(starts(fetchMock)[1][1]?.body))).toMatchObject({
                scheduled_at: '2030-07-01T09:05:00-03:00',
              })
            })

            it('trocar para Iniciar agora também é uma correção válida', async () => {
              const user = userEvent.setup()
              await refused(user)

              await user.click(screen.getByRole('radio', { name: 'Iniciar agora' }))

              await waitFor(async () => expect(await reviewButton()).toBeEnabled())
            })

            it('recarregar não esquece a recusa', async () => {
              const user = userEvent.setup()
              const { fetchMock } = await refused(user)

              await reload(user)

              expect(scheduleInput()).toHaveValue('2030-07-01T09:00')
              expect(await screen.findByRole('alert')).toHaveTextContent('já passou')
              expect(await schedulingButton()).toBeDisabled()
              expect(starts(fetchMock)).toHaveLength(1)
            })
          })

          describe('aviso de sobretaxa', () => {
            const NOTE = 'Texto da API: +7% de sobretaxa neste envio.'
            const region = () => screen.findByRole('region', { name: 'Estimativa de custo' })

            it('mostra o texto da API, sem acrescentar cálculo', async () => {
              stubServer({ estimate: () => json({ ...ESTIMATE, surcharge_note: NOTE }) })
              await ready(userEvent.setup())

              expect(within(await region()).getByText(NOTE)).toBeInTheDocument()
              // Os valores continuam os da API: a nota não entra em nenhuma conta da tela.
              expect(within(await region()).getByText('Custo máximo').nextSibling?.textContent).toBe(
                formatUSD(0.13),
              )
            })

            it('sem nota da API, não há aviso', async () => {
              stubServer()
              await ready(userEvent.setup())

              expect(await region()).toBeInTheDocument()
              expect(screen.queryByText(/sobretaxa/i)).not.toBeInTheDocument()
            })

            it('mudança de versão tira o aviso antes de a nova estimativa chegar', async () => {
              const answer = deferred<Response>()
              const estimate = vi.fn(
                async (): Promise<Response> => json({ ...ESTIMATE, surcharge_note: NOTE }),
              )
              const { server } = stubServer({ estimate })
              const user = userEvent.setup()
              await ready(user)
              expect(await screen.findByText(NOTE)).toBeInTheDocument()

              estimate.mockImplementation(() => answer.promise)
              server.current = { ...server.current, config_version: 2 }
              act(() => {
                focusManager.setFocused(false)
                focusManager.setFocused(true)
              })

              await waitFor(() => expect(screen.queryByText(NOTE)).not.toBeInTheDocument())
              answer.resolve(json(ESTIMATE))
              await waitFor(() => expect(estimate).toHaveBeenCalled())
              expect(screen.queryByText(/sobretaxa/i)).not.toBeInTheDocument()
            })

            it('nova estimativa com outra nota substitui a anterior', async () => {
              const estimate = vi.fn(async () => json({ ...ESTIMATE, surcharge_note: NOTE }))
              const { server } = stubServer({ estimate })
              const user = userEvent.setup()
              await ready(user)
              expect(await screen.findByText(NOTE)).toBeInTheDocument()

              const updated = 'Texto novo da API: +9%.'
              estimate.mockImplementation(async () => json({ ...ESTIMATE, surcharge_note: updated }))
              server.current = { ...server.current, recipients_version: 2 }
              act(() => {
                focusManager.setFocused(false)
                focusManager.setFocused(true)
              })

              expect(await screen.findByText(updated)).toBeInTheDocument()
              expect(screen.queryByText(NOTE)).not.toBeInTheDocument()
            })

            it('estimativa com erro não mantém o aviso anterior', async () => {
              const estimate = vi.fn(async () => json({ ...ESTIMATE, surcharge_note: NOTE }))
              stubServer({ estimate })
              const user = userEvent.setup()
              const button = await ready(user)
              expect(await screen.findByText(NOTE)).toBeInTheDocument()

              estimate.mockImplementation(async () =>
                json({ error: { code: 'internal_error', message: 'Falhou.' } }, 500),
              )
              await user.click(button)

              await waitFor(() => expect(screen.queryByText(NOTE)).not.toBeInTheDocument(), {
                timeout: 4000,
              })
            })
          })

          it('voltar e retornar não aprova nada nem chama o start', async () => {
            const { fetchMock } = stubServer()
            const user = userEvent.setup()
            await openReview(user)

            await user.click(screen.getByRole('button', { name: 'Voltar' }))
            await user.click(await screen.findByRole('button', { name: 'Continuar para a revisão' }))

            expect(await configButton()).toBeInTheDocument()
            expect(stored()?.reviewedConfigVersion).toBeNull()
            expect(await reviewButton()).toBeDisabled()
            expect(starts(fetchMock)).toEqual([])
          })

          it('recarregar a Tela 3 não dispara nada e mantém o agendamento', async () => {
            const { fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)
            await user.click(screen.getByRole('radio', { name: 'Agendar início' }))
            pick('2030-07-01T09:00')
            await waitFor(() => expect(stored()?.schedule).toMatchObject({ mode: 'scheduled' }))

            await reload(user)

            expect(await screen.findByRole('radio', { name: 'Agendar início' })).toBeChecked()
            expect(scheduleInput()).toHaveValue('2030-07-01T09:00')
            expect(starts(fetchMock)).toEqual([])
          })

          it('teclado: abre, confirma com Enter e Esc fecha sem iniciar', async () => {
            const { fetchMock } = stubServer()
            const user = userEvent.setup()
            const button = await ready(user)

            button.focus()
            await user.keyboard('{Enter}')
            await screen.findByRole('dialog')
            await waitFor(() => expect(screen.getByRole('dialog')).toHaveFocus())
            await user.keyboard('{Escape}')
            await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
            expect(starts(fetchMock)).toEqual([])

            button.focus()
            await user.keyboard('{Enter}')
            const reopened = within(await screen.findByRole('dialog'))
            expect(reopened.getByLabelText(/Digite o nome da campanha/)).toHaveValue('')
            const confirm = reopened.getByRole('button', { name: 'Disparar 2 mensagens' })
            await waitFor(() => expect(screen.getByRole('dialog')).toHaveFocus())
            await user.tab()
            await user.keyboard(`${NAME}`)
            await waitFor(() => expect(confirm).toBeEnabled())
            await user.keyboard('{Enter}')

            await waitFor(() => expect(starts(fetchMock)).toHaveLength(1))
          })

          it('teclado: a escolha do início funciona pelas setas', async () => {
            stubServer()
            const user = userEvent.setup()
            await approved(user)

            screen.getByRole('radio', { name: 'Iniciar agora' }).focus()
            await user.keyboard('{ArrowRight}')

            expect(screen.getByRole('radio', { name: 'Agendar início' })).toBeChecked()
            expect(scheduleInput()).toBeInTheDocument()
          })

          it('descartar sai do assistente mesmo quando a recarga mostra a campanha cancelada primeiro', async () => {
            const { server, fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)
            const implementation = fetchMock.getMockImplementation() as typeof fetch
            const slow = deferred<Response>()
            fetchMock.mockImplementation((input, init) => {
              const { pathname } = new URL(String(input))
              if (pathname === '/campaigns/7/cancel') {
                server.current = { ...server.current, status: 'cancelled' }
              }
              // A campanha volta antes da estimativa: é a ordem que troca a tela durante o cancelamento.
              if (pathname === '/campaigns/7/estimate' && server.current.status === 'cancelled') {
                return slow.promise
              }
              return implementation(input, init)
            })

            await user.click(screen.getByRole('button', { name: 'Descartar' }))
            await user.click(await screen.findByRole('button', { name: 'Descartar campanha' }))

            await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent(/^\/campanhas$/))
            expect(loadWizard(USER.id)).toBeNull()
          })

          it('descartar cancela só depois de confirmar', async () => {
            const { fetchMock } = stubServer()
            const user = userEvent.setup()
            await approved(user)

            await user.click(screen.getByRole('button', { name: 'Descartar' }))
            expect(posts(fetchMock, '/campaigns/7/cancel')).toEqual([])
            await user.click(await screen.findByRole('button', { name: 'Descartar campanha' }))

            await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent(/^\/campanhas$/))
            expect(posts(fetchMock, '/campaigns/7/cancel')).toHaveLength(1)
            expect(loadWizard(USER.id)).toBeNull()
          })
        })

        it('recarregar preserva a aprovação quando nada mudou', async () => {
          stubServer()
          const user = userEvent.setup()
          await approved(user)

          await reload(user)

          expect(await screen.findByText('Configuração revisada.')).toBeInTheDocument()
          expect(screen.getByRole('region', { name: 'Preview por destinatário' })).toBeInTheDocument()
        })

        it('recarregar com configuração nova não aprova os dados novos', async () => {
          const { server } = stubServer()
          const user = userEvent.setup()
          await approved(user)
          cleanup()
          server.current = { ...FILE_CAMPAIGN, config_version: 2, budget_cap_usd: '12.00' }

          renderPage()
          await user.click(await screen.findByRole('button', { name: 'Retomar campanha' }))

          expect(await screen.findByText('A configuração mudou depois da sua revisão')).toBeInTheDocument()
          expect(screen.getByText('US$ 12,00')).toBeInTheDocument()
          expect(stored()?.reviewedConfigVersion).toBe(0)
        })

        it('recarregar com lista nova não abre a revisão', async () => {
          const { server, fetchMock } = stubServer()
          const user = userEvent.setup()
          await approved(user)
          cleanup()
          server.current = { ...FILE_CAMPAIGN, recipients_version: 5 }

          renderPage()
          await user.click(await screen.findByRole('button', { name: 'Retomar campanha' }))

          expect(await screen.findByText('A lista de destinatários mudou')).toBeInTheDocument()
          expect(screen.getByRole('region', { name: 'Campanha e arquivo' })).toBeInTheDocument()
          expect(screen.queryByRole('region', { name: 'Preview por destinatário' })).not.toBeInTheDocument()
          expect(screen.getByRole('button', { name: /Revisão e disparo/ })).toBeDisabled()
          expect(posts(fetchMock, '/campaigns')).toHaveLength(1)
        })

        it('divergência já detectada continua explicada depois de recarregar', async () => {
          const { server } = stubServer()
          const user = userEvent.setup()
          await approved(user)
          server.current = { ...FILE_CAMPAIGN, recipients_version: 5 }
          focusWindow()
          await screen.findByText('A lista de destinatários mudou')
          await waitFor(() => expect(stored()?.lastUpload?.signature).toBe(STALE_UPLOAD))

          await reload(user)

          expect(await screen.findByText('A lista de destinatários mudou')).toBeInTheDocument()
          expect(screen.getByRole('button', { name: /Revisão e disparo/ })).toBeDisabled()
        })

        it('sessionStorage antigo, sem dono, não é restaurado nem oferece retomada', async () => {
          sessionStorage.setItem(
            'disparador.nova_campanha',
            JSON.stringify({
              version: 2,
              snapshot: {
                campaignId: 7,
                details: { ...initialWizardState().details, name: 'De quem?' },
                savedDetails: { ...initialWizardState().details, name: 'De quem?' },
                mapping: initialWizardState().mapping,
                schedule: { mode: 'now' },
                lastUpload: null,
              },
            }),
          )
          stubServer()
          renderPage()

          expect(await screen.findByLabelText('Nome')).toHaveValue('')
          expect(screen.queryByRole('button', { name: 'Retomar campanha' })).not.toBeInTheDocument()
          expect(sessionStorage.getItem('disparador.nova_campanha')).toBeNull()
        })

        it('campanha iniciada em outra aba interrompe a edição e oferece o detalhe', async () => {
          const { server } = stubServer()
          const user = userEvent.setup()
          await approved(user)

          server.current = { ...FILE_CAMPAIGN, status: 'running' }
          focusWindow()

          expect(await screen.findByText('Esta campanha não pode mais ser editada')).toBeInTheDocument()
          expect(screen.getByRole('link', { name: 'Abrir a campanha' })).toHaveAttribute('href', '/campanhas/7')
          expect(screen.queryByRole('region', { name: 'Revisão e disparo' })).not.toBeInTheDocument()
          await waitFor(() => expect(stored()).toBeNull())
        })

        it('PATCH recusado por campanha iniciada interrompe a Tela 1', async () => {
          const { fetchMock } = stubServer()
          const implementation = fetchMock.getMockImplementation() as typeof fetch
          fetchMock.mockImplementation(async (input, init) =>
            init?.method === 'PATCH' && new URL(String(input)).pathname === '/campaigns/7'
              ? json({ error: { code: 'campaign_not_draft', message: 'Campanha já iniciada.' } }, 409)
              : implementation(input, init),
          )
          const user = userEvent.setup()
          renderPage()
          await fillFirstStep(user)
          await user.click(screen.getByRole('button', { name: 'Continuar' }))
          await user.click(await screen.findByRole('button', { name: 'Voltar' }))
          await user.type(await screen.findByLabelText('Nome'), ' novo')
          await user.click(screen.getByRole('button', { name: 'Continuar' }))

          expect(await screen.findByText('Campanha já iniciada.')).toBeInTheDocument()
          expect(screen.queryByLabelText('Nome')).not.toBeInTheDocument()
          expect(screen.getByRole('link', { name: 'Abrir a campanha' })).toBeInTheDocument()
        })

        it('nenhum caminho da revisão chama o start', async () => {
          const { fetchMock } = stubServer()
          const user = userEvent.setup()
          await approved(user)
          focusWindow()

          await user.click(screen.getByRole('button', { name: 'Voltar' }))
          await screen.findByRole('region', { name: 'Mapeamento e validação' })

          expect(posts(fetchMock, '/campaigns/7/start')).toEqual([])
          expect(posts(fetchMock, '/campaigns')).toHaveLength(1)
        })
      })
    })
  })
})
