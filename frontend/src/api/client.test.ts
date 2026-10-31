import { setToken } from '@/auth/tokenStore'

import { api, ApiError, setUnauthorizedHandler } from './client'

function jsonResponse(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status })
}

const fetchMock = vi.fn<typeof fetch>()

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  setToken(null)
  setUnauthorizedHandler(null)
})

describe('api', () => {
  it('injeta o Bearer quando há token', async () => {
    setToken('abc')
    fetchMock.mockResolvedValue(jsonResponse(200, { id: 1 }))

    await api.get('/auth/me')

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://localhost:8000/auth/me')
    expect(new Headers(init?.headers).get('Authorization')).toBe('Bearer abc')
  })

  it('envia os cabeçalhos da operação', async () => {
    const fetchMock = vi.fn<typeof fetch>(async () => new Response('{}', { status: 201 }))
    vi.stubGlobal('fetch', fetchMock)

    await api.post('/campaigns', {
      body: { name: 'x' },
      header: { 'Idempotency-Key': 'chave' },
    })

    const [, init] = fetchMock.mock.calls[0] ?? []
    expect(new Headers(init?.headers).get('Idempotency-Key')).toBe('chave')
  })

  it('não envia Bearer com auth: false', async () => {
    setToken('abc')
    fetchMock.mockResolvedValue(jsonResponse(200, {}))

    await api.post('/auth/token', { form: new URLSearchParams(), auth: false })

    const [, init] = fetchMock.mock.calls[0]
    expect(new Headers(init?.headers).has('Authorization')).toBe(false)
  })

  it('transforma o erro padrão da API em exceção com a mensagem dela', async () => {
    fetchMock.mockResolvedValue(
      jsonResponse(409, { error: { code: 'campaign_locked', message: 'Campanha travada.' } }),
    )

    const error = await api.get('/auth/me').catch((e: unknown) => e)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      status: 409,
      code: 'campaign_locked',
      message: 'Campanha travada.',
    })
  })

  it('usa mensagem em português quando a resposta não é JSON', async () => {
    fetchMock.mockResolvedValue(new Response('<html>Bad Gateway</html>', { status: 503 }))

    await expect(api.get('/auth/me')).rejects.toThrow('Serviço indisponível.')
  })

  it('traduz falha de rede', async () => {
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'))

    await expect(api.get('/auth/me')).rejects.toMatchObject({
      status: 0,
      message: 'Não foi possível conectar à API.',
    })
  })

  it('chama o logout no 401 de uma requisição autenticada', async () => {
    const onUnauthorized = vi.fn()
    setUnauthorizedHandler(onUnauthorized)
    setToken('abc')
    fetchMock.mockResolvedValue(jsonResponse(401, { error: { code: 'unauthorized', message: 'x' } }))

    await expect(api.get('/auth/me')).rejects.toBeInstanceOf(ApiError)

    expect(onUnauthorized).toHaveBeenCalledOnce()
  })

  it('senha errada no login não dispara logout', async () => {
    const onUnauthorized = vi.fn()
    setUnauthorizedHandler(onUnauthorized)
    fetchMock.mockResolvedValue(
      jsonResponse(401, { error: { code: 'unauthorized', message: 'E-mail ou senha inválidos.' } }),
    )

    await expect(
      api.post('/auth/token', { form: new URLSearchParams(), auth: false }),
    ).rejects.toThrow('E-mail ou senha inválidos.')

    expect(onUnauthorized).not.toHaveBeenCalled()
  })

  it('401 atrasado do token antigo não derruba a sessão nova', async () => {
    const onUnauthorized = vi.fn()
    setUnauthorizedHandler(onUnauthorized)
    setToken('antigo')
    fetchMock.mockImplementation(async () => {
      setToken('novo')
      return jsonResponse(401, {})
    })

    await expect(api.get('/auth/me')).rejects.toBeInstanceOf(ApiError)

    expect(onUnauthorized).not.toHaveBeenCalled()
  })

  it('download devolve o arquivo com o Bearer, sem tratar como JSON', async () => {
    setToken('abc')
    fetchMock.mockResolvedValue(new Response('linha;telefone\n', { status: 200 }))

    const blob = await api.download('/campaigns/{campaign_id}/recipients/export.csv', {
      path: { campaign_id: 7 },
    })

    expect(await blob.text()).toBe('linha;telefone\n')
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://localhost:8000/campaigns/7/recipients/export.csv')
    expect(new Headers(init?.headers).get('Authorization')).toBe('Bearer abc')
  })

  it('download transforma erro da API em exceção', async () => {
    fetchMock.mockResolvedValue(
      jsonResponse(404, { error: { code: 'campaign_not_found', message: 'Campanha não encontrada.' } }),
    )

    await expect(
      api.download('/campaigns/{campaign_id}/recipients/export.csv', { path: { campaign_id: 7 } }),
    ).rejects.toMatchObject({ code: 'campaign_not_found', message: 'Campanha não encontrada.' })
  })
})
