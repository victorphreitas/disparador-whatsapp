import { providerIdentity } from './providerIdentity'

describe('providerIdentity', () => {
  it('mock é simulação, mesmo com /health dizendo sandbox', () => {
    expect(providerIdentity('mock', { provider: 'mock', sandbox: true })).toMatchObject({
      name: 'Simulação (mock)',
      environment: 'simulation',
      badge: 'SIMULAÇÃO',
    })
    expect(providerIdentity('mock').badge).toBe('SIMULAÇÃO')
  })

  it('360dialog no sandbox é SANDBOX', () => {
    expect(providerIdentity('d360', { provider: 'd360', sandbox: true })).toMatchObject({
      name: '360dialog',
      environment: 'sandbox',
      badge: 'SANDBOX',
    })
  })

  it('Meta com número de teste não é chamada de sandbox', () => {
    expect(providerIdentity('meta', { provider: 'meta', sandbox: true })).toMatchObject({
      environment: 'test_number',
      badge: 'NÚMERO DE TESTE',
    })
  })

  it('fora do sandbox é envio real, sem selo', () => {
    expect(providerIdentity('d360', { provider: 'd360', sandbox: false })).toMatchObject({
      environment: 'live',
      badge: null,
    })
  })

  it('/health de outro provedor não confirma o ambiente da campanha', () => {
    for (const health of [undefined, null, { provider: 'mock', sandbox: true }]) {
      expect(providerIdentity('d360', health)).toMatchObject({ environment: 'unconfirmed', badge: null })
    }
  })

  it('provedor desconhecido aparece pelo código', () => {
    expect(providerIdentity('outro').name).toBe('outro')
  })
})
