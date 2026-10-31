import { newUuid } from './uuid'

const UUID_V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/

describe('newUuid', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('usa o gerador do navegador quando ele existe', () => {
    expect(newUuid()).toMatch(UUID_V4)
  })

  it('funciona fora de contexto seguro, sem randomUUID', () => {
    vi.stubGlobal('crypto', {
      getRandomValues: (bytes: Uint8Array) => bytes.fill(0xff),
    })
    expect(newUuid()).toBe('ffffffff-ffff-4fff-bfff-ffffffffffff')
  })
})
