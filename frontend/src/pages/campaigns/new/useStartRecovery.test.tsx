import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'

import { useStartCampaign } from '@/api/campaigns'
import { setToken } from '@/auth/tokenStore'

import { useStartRecovery } from './useStartRecovery'

const CAMPAIGN = {
  id: 7,
  name: 'Bodytech',
  description: null,
  status: 'draft',
  counts: {},
  recipients_version: 2,
  config_version: 1,
  rate_per_second: null,
  send_window_start: null,
  send_window_end: null,
  budget_cap_usd: null,
  button_outcomes: {},
}

const START = { campaignId: 7, expectedRecipientsVersion: 2, expectedConfigVersion: 1 }

function stub(campaign: () => Response) {
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const { pathname } = new URL(String(input))
    if (pathname === '/campaigns/7/start') throw new TypeError('Failed to fetch')
    if (pathname === '/campaigns/7' && init?.method === 'GET') return campaign()
    return new Response('{}', { status: 404 })
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const count = (fetchMock: ReturnType<typeof stub>, path: string, method: string) =>
  fetchMock.mock.calls.filter(
    ([input, init]) => new URL(String(input)).pathname === path && init?.method === method,
  ).length

function setup() {
  setToken('valido')
  const dispatch = vi.fn()
  // Mesmo padrão do aplicativo: nenhuma query ou mutation repete por conta própria aqui.
  const client = new QueryClient()
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  const { result } = renderHook(
    () => ({ start: useStartCampaign(), recovery: useStartRecovery(7, dispatch) }),
    { wrapper },
  )
  return { result, dispatch }
}

async function startAndFail(result: ReturnType<typeof setup>['result']) {
  await act(async () => {
    await result.current.start.mutateAsync(START).catch(result.current.recovery.handleStartError)
  })
}

describe('falha de rede no start', () => {
  it('uma única tentativa, seguida só da consulta do estado', async () => {
    const fetchMock = stub(() => new Response(JSON.stringify(CAMPAIGN)))
    const { result, dispatch } = setup()

    await startAndFail(result)
    await waitFor(() =>
      expect(dispatch).toHaveBeenCalledWith({ type: 'START_CHECKED', draft: true }),
    )

    expect(count(fetchMock, '/campaigns/7/start', 'POST')).toBe(1)
    expect(count(fetchMock, '/campaigns/7', 'GET')).toBeGreaterThanOrEqual(1)
    expect(dispatch.mock.calls[0][0]).toMatchObject({
      type: 'RECOVER',
      recovery: { action: 'verify_start' },
    })
  })

  it('consultar de novo também não repete o start', async () => {
    const fetchMock = stub(() => new Response(JSON.stringify(CAMPAIGN)))
    const { result } = setup()

    await startAndFail(result)
    await act(() => result.current.recovery.verify())

    expect(count(fetchMock, '/campaigns/7/start', 'POST')).toBe(1)
  })

  it('campanha que saiu de rascunho é tratada pelo estado lido, sem liberar nova tentativa', async () => {
    stub(() => new Response(JSON.stringify({ ...CAMPAIGN, status: 'running' })))
    const { result, dispatch } = setup()

    await startAndFail(result)

    await waitFor(() =>
      expect(dispatch).toHaveBeenCalledWith({ type: 'START_CHECKED', draft: false }),
    )
    expect(dispatch).toHaveBeenCalledWith({
      type: 'SERVER_SEEN',
      campaign: expect.objectContaining({ status: 'running' }) as unknown,
    })
  })

  it('sem conseguir consultar, não libera nova tentativa', async () => {
    stub(() => new Response('{}', { status: 503 }))
    const { result, dispatch } = setup()

    await startAndFail(result)

    await waitFor(() =>
      expect(dispatch).toHaveBeenCalledWith({ type: 'START_CHECKED', draft: false }),
    )
    expect(dispatch).not.toHaveBeenCalledWith({ type: 'START_CHECKED', draft: true })
  })
})
