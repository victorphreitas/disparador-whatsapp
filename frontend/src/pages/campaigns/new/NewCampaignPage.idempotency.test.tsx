import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'

import { Providers } from '@/app/Providers'
import { AppRoutes } from '@/app/routes'
import { setToken } from '@/auth/tokenStore'

import { clearWizard, loadWizard } from './wizardStorage'

const ANA = { id: 1, email: 'ana@exemplo.com', name: 'Ana', role: 'analyst', is_active: true }
const BIA = { id: 2, email: 'bia@exemplo.com', name: 'Bia', role: 'analyst', is_active: true }
const USERS: Record<string, typeof ANA> = { 'token-ana': ANA, 'token-bia': BIA }
const HEALTH = { status: 'ok', env: 'development', provider: 'mock', sandbox: true, db: 'ok' }
const STORAGE_KEY = 'disparador.nova_campanha'
const PHONE = '5521997436706'
const CSV = ['telefone;nome;opt_in', `${PHONE};Ana;sim`].join('\n')

type Body = Record<string, unknown>
interface Stored extends Body {
  id: number
  status: string
  config_version: number
  created_by: number
}

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status })
}

function apiError(status: number, code: string, message: string, details: unknown = null) {
  return json({ error: { code, message, details } }, status)
}

/** A API de verdade, nas regras que importam aqui: chave por usuário, payload igual e versão da configuração. */
function fakeApi() {
  const byKey = new Map<string, { campaign: Stored; payload: string }>()
  const server = {
    campaigns: [] as Stored[],
    posts: [] as { key: string | null; body: Body; token: string | null; storedKey: unknown }[],
    patches: [] as Body[],
    /** O servidor processa e grava, mas a resposta não chega ao navegador. */
    loseResponses: 0,
    failNext: null as null | (() => Response),
    failGet: false,
    requests: [] as string[],
  }

  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const { pathname } = new URL(String(input))
    const method = init?.method ?? 'GET'
    const headers = new Headers(init?.headers)
    const bearer = headers.get('Authorization')
    const token = bearer ? bearer.replace('Bearer ', '') : null
    server.requests.push(`${method} ${pathname}`)

    if (pathname === '/auth/token') {
      const email = new URLSearchParams(String(init?.body)).get('username') ?? ''
      return json({ access_token: `token-${email.split('@')[0]}`, token_type: 'bearer' })
    }
    if (pathname === '/auth/me') {
      const user = token ? USERS[token] : undefined
      return user ? json(user) : apiError(401, 'unauthorized', 'Sessão expirada.')
    }
    if (pathname === '/health') return json(HEALTH)

    if (pathname === '/campaigns' && method === 'POST') {
      const key = headers.get('Idempotency-Key')
      const body = JSON.parse(String(init?.body)) as Body
      const raw = sessionStorage.getItem(STORAGE_KEY)
      server.posts.push({
        key,
        body,
        token,
        storedKey: raw && (JSON.parse(raw) as { snapshot: Body }).snapshot.creationKey,
      })
      if (server.failNext) {
        const respond = server.failNext
        server.failNext = null
        return respond()
      }
      const scope = `${token}:${key}`
      const payload = JSON.stringify(body)
      const known = byKey.get(scope)
      let response: Response
      if (known && known.payload !== payload) {
        response = apiError(409, 'idempotency_key_conflict', 'Outros dados.', {
          campaign_id: known.campaign.id,
        })
      } else if (known) {
        response = json(known.campaign, 200)
      } else {
        const campaign: Stored = {
          description: null,
          rate_per_second: null,
          send_window_start: null,
          send_window_end: null,
          budget_cap_usd: null,
          button_outcomes: {},
          ...body,
          id: 40 + server.campaigns.length,
          status: 'draft',
          recipients_version: 0,
          config_version: 0,
          created_by: token ? (USERS[token]?.id ?? 0) : 0,
          counts: {},
        }
        server.campaigns.push(campaign)
        byKey.set(scope, { campaign, payload })
        response = json(campaign, 201)
      }
      if (server.loseResponses > 0) {
        server.loseResponses -= 1
        throw new TypeError('Failed to fetch')
      }
      return response
    }

    const match = /^\/campaigns\/(\d+)$/.exec(pathname)
    const campaign = server.campaigns.find((item) => item.id === Number(match?.[1]))
    if (match && campaign && method === 'PATCH') {
      const body = JSON.parse(String(init?.body)) as Body
      server.patches.push(body)
      if (campaign.status !== 'draft') {
        return apiError(409, 'campaign_not_draft', 'A campanha não é mais rascunho.')
      }
      const { expected_config_version: expected, ...changes } = body
      const config = Object.keys(changes).some((field) =>
        ['rate_per_second', 'send_window_start', 'send_window_end', 'budget_cap_usd'].includes(field),
      )
      if (config && expected !== campaign.config_version) {
        return apiError(409, 'campaign_config_changed', 'A configuração mudou.')
      }
      Object.assign(campaign, changes)
      if (config) campaign.config_version += 1
      return json(campaign)
    }
    if (match && campaign) {
      return server.failGet ? apiError(503, 'unavailable', 'Indisponível.') : json(campaign)
    }
    if (pathname === '/templates') return json([])
    if (pathname === '/campaigns') return json({ items: [], total: 0, page: 1, page_size: 50 })
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return server
}

type User = ReturnType<typeof userEvent.setup>

function Path() {
  return <output data-testid="path">{useLocation().pathname}</output>
}

function open(token = 'token-ana') {
  setToken(token)
  return render(
    <Providers>
      <MemoryRouter initialEntries={['/campanhas/nova']}>
        <AppRoutes />
        <Path />
      </MemoryRouter>
    </Providers>,
  )
}

/** F5: some tudo que vive em memória; o sessionStorage fica. */
function reload(token = 'token-ana') {
  cleanup()
  return open(token)
}

const nameField = () => screen.findByLabelText('Nome')
const continueButton = () => screen.findByRole('button', { name: 'Continuar' })
const mapping = () => screen.findByRole('region', { name: 'Mapeamento e validação' })

async function chooseFile(user: User) {
  await user.upload(
    await screen.findByLabelText('Arquivo CSV'),
    new File([CSV], 'lista.csv', { type: 'text/csv' }),
  )
  await screen.findByText(/1 linha no total/)
}

async function fill(user: User, name = 'Maio') {
  await user.type(await nameField(), name)
  await chooseFile(user)
}

async function retype(user: User, label: string, value: string) {
  const field = await screen.findByLabelText(label)
  await user.clear(field)
  await user.type(field, value)
}

/** Ponto de partida de quase tudo: o POST gravou, mas o navegador só viu a falha. */
async function loseFirstResponse(user: User, server: ReturnType<typeof fakeApi>) {
  server.loseResponses = 1
  await fill(user)
  await user.click(await continueButton())
  await screen.findByText('Não foi possível conectar à API.')
  expect(server.campaigns).toHaveLength(1)
}

const storedKey = () => loadWizard(ANA.id)?.creationKey

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn()
})

afterEach(() => {
  cleanup()
  clearWizard()
  setToken(null)
})

describe('criação idempotente (D38)', () => {
  it('grava a chave antes do POST, de forma síncrona, e a envia no cabeçalho', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await fill(user)
    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()

    await user.click(await continueButton())

    await mapping()
    const [post] = server.posts
    expect(post?.key).toMatch(/^[0-9a-f-]{36}$/)
    expect(post?.storedKey).toBe(post?.key)
    expect(storedKey()).toBeNull() // confirmada a criação, a chave sai
    expect(loadWizard(ANA.id)?.campaignId).toBe(40)
  })

  it('R1: resposta perdida e novo clique repetem a chave e criam uma campanha só', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)

    await user.click(await continueButton())

    await mapping()
    expect(server.posts).toHaveLength(2)
    expect(server.posts[1]?.key).toBe(server.posts[0]?.key)
    expect(server.campaigns).toHaveLength(1)
    expect(loadWizard(ANA.id)?.campaignId).toBe(40)
  })

  it.each([
    ['timeout de gateway', () => apiError(504, 'gateway_timeout', 'Tempo esgotado.')],
    ['erro interno', () => apiError(500, 'internal_error', 'Erro interno.')],
  ])('%s mantém a chave para o próximo clique', async (_, respond) => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await fill(user)
    server.failNext = respond

    await user.click(await continueButton())
    await screen.findByRole('alert')
    await user.click(await continueButton())

    await mapping()
    expect(server.posts[1]?.key).toBe(server.posts[0]?.key)
  })

  it('duplo clique não vira dois POST', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await fill(user)

    await user.dblClick(await continueButton())

    await mapping()
    expect(server.posts).toHaveLength(1)
  })

  it('R2: depois do F5 o formulário volta, nada é chamado e o próximo clique repete a chave', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    const key = server.posts[0]?.key
    server.requests.length = 0

    reload()

    expect(await nameField()).toHaveValue('Maio')
    await screen.findByText(/Seus dados voltaram/)
    expect(screen.queryByRole('button', { name: 'Retomar campanha' })).not.toBeInTheDocument()
    await act(() => new Promise((settle) => setTimeout(settle, 50)))
    expect(server.requests.filter((request) => request.includes('/campaigns'))).toEqual([])

    await user.click(await continueButton())
    await screen.findByText('Escolha o arquivo CSV para continuar.')
    expect(server.posts).toHaveLength(1)

    await chooseFile(user)
    await user.click(await continueButton())

    await mapping()
    expect(server.posts).toHaveLength(2)
    expect(server.posts[1]?.key).toBe(key)
    expect(server.campaigns).toHaveLength(1)
  })

  it('a edição depois da falha faz parte da mesma intenção e sobrevive ao F5', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    server.failNext = () => apiError(502, 'bad_gateway', 'Erro no gateway.')
    open()
    await fill(user)
    await user.click(await continueButton())
    await screen.findByRole('alert')
    const key = storedKey()

    await retype(user, 'Nome', 'Maio editado')
    await waitFor(() => expect(loadWizard(ANA.id)?.details.name).toBe('Maio editado'))
    expect(storedKey()).toBe(key)

    reload()

    expect(await nameField()).toHaveValue('Maio editado')
    expect(storedKey()).toBe(key)
  })

  it('sem conseguir gravar a chave não há POST', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await fill(user)
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('cheio', 'QuotaExceededError')
    })

    await user.click(await continueButton())

    await screen.findByText(/Não foi possível guardar os dados/)
    expect(server.posts).toEqual([])
    setItem.mockRestore()

    await user.click(await continueButton())
    await mapping()
    expect(server.posts).toHaveLength(1)
  })

  it('não guarda o CSV nem os telefones enquanto a criação está em aberto', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)

    const raw = sessionStorage.getItem(STORAGE_KEY) ?? ''
    expect(raw).toContain(server.posts[0]?.key)
    expect(raw).not.toContain(PHONE)
    expect(raw).not.toContain('lista.csv')
    expect(raw).not.toContain('token-ana')
    expect(raw).not.toContain(ANA.email)
  })
})

describe('recuperação com payload diferente (D38)', () => {
  it('adota a original, mostra o aviso e só grava no próximo clique, pelo PATCH com versão', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    await retype(user, 'Nome', 'Maio editado')
    await retype(user, 'Ritmo (mensagens por segundo)', '3')

    await user.click(await continueButton())

    await screen.findByText('Campanha original recuperada')
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled() // o clique veio do fim da página
    expect(screen.getByText(/"Maio" \(#40\) já tinha sido criada/)).toBeInTheDocument()
    expect(screen.getByText(/ainda não foram gravados \(nome, ritmo\)/)).toBeInTheDocument()
    expect(await nameField()).toHaveValue('Maio editado')
    expect(screen.getByLabelText('Ritmo (mensagens por segundo)')).toHaveValue('3')
    expect(server.patches).toEqual([])
    expect(server.campaigns[0]?.name).toBe('Maio')
    expect(loadWizard(ANA.id)).toMatchObject({ campaignId: 40, creationKey: null })

    await user.click(await continueButton())

    await mapping()
    expect(server.patches).toEqual([
      { name: 'Maio editado', rate_per_second: '3', expected_config_version: 0 },
    ])
    expect(server.posts).toHaveLength(2)
    expect(server.campaigns).toHaveLength(1)
    expect(server.campaigns[0]).toMatchObject({ name: 'Maio editado', config_version: 1 })
  })

  it('o F5 no meio da recuperação cai na retomada da campanha adotada', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    await retype(user, 'Nome', 'Maio editado')
    await user.click(await continueButton())
    await screen.findByText('Campanha original recuperada')

    reload()

    await screen.findByRole('button', { name: 'Retomar campanha' })
    expect(server.posts).toHaveLength(2)
  })

  it('configuração alterada depois da recuperação cai no conflito de D34, sem gravar por cima', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    await retype(user, 'Ritmo (mensagens por segundo)', '3')
    await user.click(await continueButton())
    await screen.findByText('Campanha original recuperada')

    const [campaign] = server.campaigns
    Object.assign(campaign as Stored, { rate_per_second: '9.00', config_version: 1 })
    await user.click(await continueButton())

    await waitFor(() => expect(server.patches).toHaveLength(1))
    expect(server.patches[0]).toMatchObject({ rate_per_second: '3', expected_config_version: 0 })
    expect(campaign?.rate_per_second).toBe('9.00')
    await screen.findByRole('button', { name: 'Usar os valores atuais' })
  })

  it('original fora de rascunho vai para a interrupção, sem PATCH nem nova campanha', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    Object.assign(server.campaigns[0] as Stored, { status: 'running' })
    await retype(user, 'Nome', 'Maio editado')

    await user.click(await continueButton())

    await screen.findByText('Esta campanha não pode mais ser editada')
    expect(screen.getByText(/#40 criada por este pedido foi recuperada/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Abrir a campanha' })).toHaveAttribute(
      'href',
      '/campanhas/40',
    )
    expect(server.patches).toEqual([])
    expect(server.campaigns).toHaveLength(1)
    await waitFor(() => expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull())
  })

  it('se a leitura falhar, nada é adotado e o próximo clique tenta de novo com a mesma chave', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    const key = storedKey()
    await retype(user, 'Nome', 'Maio editado')
    server.failGet = true

    await user.click(await continueButton())

    await screen.findByText(/#40 já existe, mas não foi possível lê-la/)
    expect(storedKey()).toBe(key)
    expect(loadWizard(ANA.id)?.campaignId).toBeNull()

    server.failGet = false
    await user.click(await continueButton())

    await screen.findByText('Campanha original recuperada')
    expect(server.posts[2]?.key).toBe(key)
  })
})

describe('repetição aceita (200)', () => {
  it('campanha já fora de rascunho interrompe em vez de avançar', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    Object.assign(server.campaigns[0] as Stored, { status: 'cancelled' })

    await user.click(await continueButton())

    await screen.findByText('Esta campanha não pode mais ser editada')
    expect(server.campaigns).toHaveLength(1)
    await waitFor(() => expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull())
  })

  it('campanha editada em outra aba não é sobrescrita: avisa e mantém os desfechos dela', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    Object.assign(server.campaigns[0] as Stored, {
      budget_cap_usd: '5.00',
      button_outcomes: { '0': 'interest' },
      config_version: 2,
    })

    await user.click(await continueButton())

    await screen.findByText('Campanha original recuperada')
    expect(screen.getByText(/teto de orçamento/)).toBeInTheDocument()
    expect(server.patches).toEqual([])
    expect(loadWizard(ANA.id)).toMatchObject({
      baseConfigVersion: 2,
      savedOutcomes: { '0': 'interest' },
      mapping: { outcomes: { '0': 'interest' } },
    })
  })
})

describe('descartar a tentativa sem campanha confirmada', () => {
  const discardButton = () => screen.findByRole('button', { name: 'Descartar tentativa' })

  async function askToDiscard(user: User) {
    await user.click(await discardButton())
    return screen.findByRole('dialog')
  }

  it('só aparece com uma criação em aberto', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await fill(user)
    expect(screen.queryByRole('button', { name: 'Descartar tentativa' })).not.toBeInTheDocument()

    await user.click(await continueButton())
    await mapping()
    await user.click(screen.getByRole('button', { name: 'Voltar' }))

    await continueButton()
    expect(screen.queryByRole('button', { name: 'Descartar tentativa' })).not.toBeInTheDocument()
    expect(server.posts).toHaveLength(1)
  })

  it('fica desabilitada enquanto o POST está no ar', async () => {
    fakeApi()
    const user = userEvent.setup()
    open()
    await fill(user)
    let answer: (response: Response) => void = () => undefined
    const fetchMock = vi.mocked(fetch)
    const api = fetchMock.getMockImplementation() as typeof fetch
    fetchMock.mockImplementation((input, init) =>
      init?.method === 'POST'
        ? new Promise<Response>((settle) => {
            answer = settle
          })
        : api(input, init),
    )

    await user.click(await continueButton())

    expect(await discardButton()).toBeDisabled()
    answer(apiError(500, 'internal_error', 'Erro interno.'))
    await waitFor(async () => expect(await discardButton()).toBeEnabled())
  })

  it('pede confirmação e avisa do rascunho; manter não muda nada', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    const key = storedKey()

    const dialog = await askToDiscard(user)

    expect(dialog).toHaveTextContent(/um rascunho pode já existir/)
    expect(dialog).toHaveTextContent(/não é cancelado aqui/)
    await user.click(within(dialog).getByRole('button', { name: 'Manter tentativa' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(await nameField()).toHaveValue('Maio')
    expect(storedKey()).toBe(key)
  })

  it('depois do F5: limpa tudo, não chama a API e a próxima criação tem chave nova', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    const key = server.posts[0]?.key
    reload()
    await screen.findByText(/Seus dados voltaram/)
    server.requests.length = 0

    const dialog = await askToDiscard(user)
    await user.click(within(dialog).getByRole('button', { name: 'Descartar tentativa' }))

    await waitFor(async () => expect(await nameField()).toHaveValue(''))
    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()
    expect(screen.queryByText(/Seus dados voltaram/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Descartar tentativa' })).not.toBeInTheDocument()
    await act(() => new Promise((settle) => setTimeout(settle, 50)))
    expect(server.requests.filter((request) => !request.startsWith('GET'))).toEqual([])
    expect(server.requests.filter((request) => /\/campaigns\/\d/.test(request))).toEqual([])
    expect(server.campaigns[0]?.status).toBe('draft') // o rascunho desconhecido fica como está
    expect(server.posts).toHaveLength(1)

    reload()
    expect(await nameField()).toHaveValue('')

    await fill(user, 'Nova intenção')
    await user.click(await continueButton())

    await mapping()
    expect(server.posts).toHaveLength(2)
    expect(server.posts[1]?.key).not.toBe(key)
    expect(server.campaigns).toHaveLength(2)
  })

  it('sem F5: o arquivo e o erro da tentativa também somem', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)

    const dialog = await askToDiscard(user)
    await user.click(within(dialog).getByRole('button', { name: 'Descartar tentativa' }))

    await waitFor(async () => expect(await nameField()).toHaveValue(''))
    expect(screen.queryByText('Não foi possível conectar à API.')).not.toBeInTheDocument()
    expect(screen.queryByText(/1 linha no total/)).not.toBeInTheDocument()
    expect(server.posts).toHaveLength(1)
  })
})

describe('isolamento por usuário (D38)', () => {
  async function logOut(user: User) {
    await user.click(await screen.findByRole('button', { name: /Ana/ }))
    await user.click(await screen.findByRole('menuitem', { name: 'Sair' }))
    await screen.findByRole('heading', { name: 'Entrar' })
  }

  async function logIn(user: User, email: string) {
    await user.type(await screen.findByLabelText(/e-mail/i), email)
    await user.type(screen.getByLabelText(/senha/i), 'senha-forte-123')
    await user.click(screen.getByRole('button', { name: 'Entrar' }))
  }

  it('logout voluntário apaga o rascunho e a chave: a mesma conta recomeça com chave nova', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    const key = server.posts[0]?.key

    await logOut(user)

    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()

    await logIn(user, ANA.email)

    expect(await nameField()).toHaveValue('')
    expect(screen.queryByText(/Seus dados voltaram/)).not.toBeInTheDocument()
    await fill(user, 'Outra intenção')
    await user.click(await continueButton())
    await mapping()
    expect(server.posts.at(-1)?.key).not.toBe(key)
  })

  it('logout voluntário também apaga a retomada de uma campanha já criada', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await fill(user)
    await user.click(await continueButton())
    await mapping()
    expect(loadWizard(ANA.id)?.campaignId).toBe(40)

    await logOut(user)

    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()
    expect(server.campaigns[0]?.status).toBe('draft') // sair não cancela nada
  })

  it('"Sair" na tela de falha da sessão também é voluntário', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    const fetchMock = vi.mocked(fetch)
    const api = fetchMock.getMockImplementation() as typeof fetch
    fetchMock.mockImplementation(async (input, init) =>
      String(input).endsWith('/auth/me') ? apiError(503, 'unavailable', 'Fora do ar.') : api(input, init),
    )

    cleanup()
    open()
    await user.click(await screen.findByRole('button', { name: 'Sair' }, { timeout: 8000 }))

    await screen.findByRole('heading', { name: 'Entrar' })
    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()
  }, 12000)

  it('A sai e B entra na mesma aba: nada de A aparece e a chave de A não é reaproveitada', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    const key = server.posts[0]?.key

    await logOut(user)
    await logIn(user, BIA.email)

    expect(await nameField()).toHaveValue('')
    expect(screen.queryByText(/Seus dados voltaram/)).not.toBeInTheDocument()
    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()

    await fill(user, 'Da Bia')
    await user.click(await continueButton())

    await mapping()
    const last = server.posts.at(-1)
    expect(last?.token).toBe('token-bia')
    expect(last?.key).not.toBe(key)
    expect(server.campaigns.map(({ created_by }) => created_by)).toEqual([ANA.id, BIA.id])
  })

  it('a sessão de A expira e B entra: B não vê nada, e a tentativa de A some', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    server.failNext = () => apiError(401, 'unauthorized', 'Sessão expirada.')

    await user.click(await continueButton())
    await screen.findByRole('heading', { name: 'Entrar' })
    expect(sessionStorage.getItem(STORAGE_KEY)).not.toBeNull()
    await logIn(user, BIA.email)

    expect(await nameField()).toHaveValue('')
    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()
  })

  it('token vencido descoberto no F5 também preserva a tentativa de quem volta', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    const key = server.posts[0]?.key

    reload('token-vencido')

    await screen.findByRole('heading', { name: 'Entrar' })
    expect(sessionStorage.getItem(STORAGE_KEY)).not.toBeNull()
    await logIn(user, ANA.email)

    expect(await nameField()).toHaveValue('Maio')
    await chooseFile(user)
    await user.click(await continueButton())
    await mapping()
    expect(server.posts.at(-1)?.key).toBe(key)
    expect(server.campaigns).toHaveLength(1)
  })

  it('F5 já na conta de B também descarta o que era de A', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)

    reload('token-bia')

    expect(await nameField()).toHaveValue('')
    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()
    expect(server.posts).toHaveLength(1)
  })

  it('rascunho com campanha de A não oferece retomada a B', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await fill(user)
    await user.click(await continueButton())
    await mapping()

    reload('token-bia')

    expect(await nameField()).toHaveValue('')
    expect(screen.queryByRole('button', { name: 'Retomar campanha' })).not.toBeInTheDocument()
    expect(server.requests).not.toContain('POST /campaigns/40/cancel')
  })

  it('a sessão expira e A volta: mesma pessoa, mesma intenção, mesma chave', async () => {
    const server = fakeApi()
    const user = userEvent.setup()
    open()
    await loseFirstResponse(user, server)
    const key = server.posts[0]?.key
    server.failNext = () => apiError(401, 'unauthorized', 'Sessão expirada.')

    await user.click(await continueButton())
    await screen.findByRole('heading', { name: 'Entrar' })
    expect(sessionStorage.getItem(STORAGE_KEY)).not.toBeNull()
    await logIn(user, ANA.email)

    expect(await nameField()).toHaveValue('Maio')
    await chooseFile(user)
    await user.click(await continueButton())

    await mapping()
    expect(server.posts.at(-1)?.key).toBe(key)
    expect(server.campaigns).toHaveLength(1)
  })
})
