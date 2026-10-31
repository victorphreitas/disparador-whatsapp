import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { focusManager } from '@tanstack/react-query'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'

import { Providers } from '@/app/Providers'
import { AppRoutes } from '@/app/routes'
import { setToken } from '@/auth/tokenStore'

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
const HEALTH = { status: 'ok', env: 'development', provider: 'mock', sandbox: true, db: 'ok' }

const CSV = [
  'telefone;nome;opt_in;var1',
  '5521997436706;Ana;sim;Ana',
  '5521997436707;Bia;não;Bia',
  '5521997436708;Caio;;Caio',
  '5521997436709;Davi;talvez;Davi',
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
      phone: '5521997436706',
      errors: [
        { code: 'NO_OPT_IN', message: "opt-in inválido: '5521997436706'.", level: 'error' },
        { code: 'SUPPRESSED', message: 'Número na lista de supressão.', level: 'error' },
      ],
    },
    {
      row: 4,
      phone: '5521997436707',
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
    contact: { id: index, name: `Contato ${index}`, phone_e164: '5521997436706', attributes: {} },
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

function stubCampaignFlow(
  createResponse: () => Response = () => json(FILE_CAMPAIGN, 201),
  {
    upload = (): Response | Promise<Response> => json(UPLOAD),
    preview = (index: number) => json(recipientPreview(index)),
    valid = 2,
    store = { current: { ...FILE_CAMPAIGN } as Record<string, unknown> },
  } = {},
) {
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const { pathname } = new URL(String(input))
    if (pathname === '/auth/me') return json(USER)
    if (pathname === '/health') return json(HEALTH)
    if (pathname === '/campaigns' && init?.method === 'POST') return createResponse()
    if (pathname === '/campaigns/7/cancel') return json({ ...FILE_CAMPAIGN, status: 'cancelled' })
    if (pathname === '/campaigns/7/recipients') return upload()
    if (pathname === '/campaigns/7/recipients/export.csv') return new Response('linha;motivo\n')
    if (pathname === '/campaigns/7/preview') {
      return preview(Number(new URL(String(input)).searchParams.get('index')))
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
      saveWizard({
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
      expect(loadWizard()?.campaignId).toBe(7)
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
      expect(loadWizard()).toBeNull()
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
      expect(loadWizard()?.campaignId).toBe(7)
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
      await waitFor(() => expect(loadWizard()?.details.name).toBe('Editada'))

      unmount()
      renderPage()

      await screen.findByRole('button', { name: 'Retomar campanha' })
      expect(screen.queryByLabelText('Nome')).not.toBeInTheDocument()
      expect(loadWizard()?.details.name).toBe('Editada')
      expect(loadWizard()?.mapping.phone).toBe('telefone')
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
      expect(loadWizard()?.campaignId).toBe(7)
      expect(screen.queryByLabelText('Nome')).not.toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Descartar e criar nova campanha' }))

      expect(await screen.findByLabelText('Nome')).toHaveValue('')
      expect(loadWizard()).toBeNull()
      expect(writes(fetchMock)).toEqual([])
    })
  })

  it('campanha que saiu de rascunho vai para o detalhe e não pode ser retomada', async () => {
    saveWizard({ ...initialWizardState(), campaignId: 7 })
    const fetchMock = stubApi({ campaign: { ...CAMPAIGN, status: 'running' } })
    renderPage()

    await waitFor(() => expect(screen.getByTestId('path').textContent).toBe('/campanhas/7'))
    expect(loadWizard()).toBeNull()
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
      await screen.findByRole('region', { name: 'Colunas' })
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
      expect(panel).not.toHaveTextContent('5521997436706')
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

      await user.upload(input, new File(['telefone;nome\n5521997436706;Bia\n'], 'outro.csv'))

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

      expect(await within(preview).findByText('Oi 5521997436706')).toBeInTheDocument()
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
      expect(stat('Linhas')).toHaveTextContent('4')
      expect(stat('Válidos')).toHaveTextContent('2')
      expect(stat('Ignorados')).toHaveTextContent('2')
      expect(stat('Removidos da lista anterior')).toHaveTextContent('3')
      expect(panel.getByText(/3 linha\(s\) da validação anterior saíram/)).toBeInTheDocument()
      expect(panel.getByText(/a soma passa do total de ignorados/)).toBeInTheDocument()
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
      expect(panel).not.toHaveTextContent('5521997436706')
      expect(panel).toHaveTextContent('5521*****6706')
    })

    it('não guarda telefones nem o CSV na sessão', async () => {
      stubCampaignFlow()
      const user = userEvent.setup()
      await readyToValidate(user)

      await validate(user)
      await report()

      const stored = JSON.stringify(loadWizard())
      expect(stored).not.toContain('5521997436706')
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
      await waitFor(() => expect(panel.getByText('Válidos').closest('div')).toHaveTextContent('4'))
      expect(panel.queryByRole('button', { name: 'Baixar inválidos' })).not.toBeInTheDocument()
      for (const call of uploads(fetchMock)) {
        const body = call[1]?.body as FormData
        expect(body.get('replace')).toBe('true')
      }
    })

    it('Baixar inválidos usa o export da API, com todos os inválidos', async () => {
      const fetchMock = stubCampaignFlow()
      URL.createObjectURL = vi.fn(() => 'blob:x')
      URL.revokeObjectURL = vi.fn()
      const user = userEvent.setup()
      await readyToValidate(user)
      await validate(user)

      await user.click(within(await report()).getByRole('button', { name: 'Baixar inválidos' }))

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
      expect(panel.queryByRole('button', { name: 'Baixar inválidos' })).not.toBeInTheDocument()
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
      expect(loadWizard()).toBeNull()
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
        await screen.findByRole('region', { name: 'Colunas' })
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
        expect(region.getByText('5521*****6706')).toBeInTheDocument()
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
        saveWizard({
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
        const configButton = () => screen.findByRole('button', { name: 'Confirmar configuração' })
        const stored = () => loadWizard()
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

        function stubServer() {
          // Já com a sugestão da Tela 2: gravá-la não muda nada e a versão continua em 0.
          const server = { current: { ...FILE_CAMPAIGN, ...OUTCOMES } as Record<string, unknown> }
          const fetchMock = stubCampaignFlow(undefined, {
            store: server,
            upload: () => json({ ...UPLOAD, recipients_version: server.current.recipients_version }),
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
          expect(panel.getByText('7.5 msg/s')).toBeInTheDocument()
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
          expect(mine.getByText('US$ 30')).toBeInTheDocument()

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
          expect(mine.getByText('US$ 30')).toBeInTheDocument()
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
          saveWizard({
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
          expect(screen.getByText('US$ 12')).toBeInTheDocument()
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

        it('sessionStorage antigo retoma os dados sem autorizar a revisão', async () => {
          sessionStorage.setItem(
            'disparador.nova_campanha',
            JSON.stringify({
              version: 1,
              snapshot: {
                campaignId: 7,
                details: { ...initialWizardState().details, name: 'Bodytech' },
                savedDetails: { ...initialWizardState().details, name: 'Bodytech' },
                mapping: initialWizardState().mapping,
                schedule: { mode: 'now' },
                lastUpload: { signature: null, result: { ...UPLOAD, sample_invalid: [] } },
              },
            }),
          )
          stubServer()
          const user = userEvent.setup()
          renderPage()

          await user.click(await screen.findByRole('button', { name: 'Retomar campanha' }))

          expect(await screen.findByLabelText('Nome')).toHaveValue('Bodytech')
          expect(screen.getByRole('region', { name: 'Campanha e arquivo' })).toBeInTheDocument()
          expect(screen.getByRole('button', { name: /Revisão e disparo/ })).toBeDisabled()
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
