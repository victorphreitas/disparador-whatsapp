import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'

import { Providers } from '@/app/Providers'
import { AppRoutes } from '@/app/routes'
import { setToken } from '@/auth/tokenStore'

import { initialWizardState } from './wizardReducer'
import { clearWizard, loadWizard, saveWizard } from './wizardStorage'

const USER = {
  id: 1,
  email: 'ana@exemplo.com',
  name: 'Ana',
  role: 'analyst',
  is_active: true,
  created_at: '2026-10-30T00:00:00Z',
}

const CAMPAIGN = { id: 7, name: 'Bodytech', status: 'draft', counts: {} }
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

function stubCampaignFlow(createResponse: () => Response = () => json(FILE_CAMPAIGN, 201)) {
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const { pathname } = new URL(String(input))
    if (pathname === '/auth/me') return json(USER)
    if (pathname === '/health') return json(HEALTH)
    if (pathname === '/campaigns' && init?.method === 'POST') return createResponse()
    if (pathname === '/campaigns/7/cancel') return json({ ...FILE_CAMPAIGN, status: 'cancelled' })
    if (pathname === '/campaigns/7') return json(FILE_CAMPAIGN)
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

afterEach(() => clearWizard())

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
      const fetchMock = stubCampaignFlow()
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
      expect(screen.getByText(/A validação dos destinatários ainda não está disponível/)).toBeInTheDocument()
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

    it('não envia o arquivo: a validação é da etapa seguinte', async () => {
      const fetchMock = stubCampaignFlow()
      const user = userEvent.setup()
      await openMapping(user)
      await chooseOption(user, 'Template da campanha', 'oferta_produto (pt_BR)')
      await screen.findByRole('region', { name: 'Botões' })

      const paths = fetchMock.mock.calls.map(([input]) => new URL(String(input)).pathname)
      expect(paths).not.toContain('/campaigns/7/recipients')
      expect(fetchMock.mock.calls.filter(([, init]) => init?.method === 'PATCH')).toEqual([])
    })
  })
})
