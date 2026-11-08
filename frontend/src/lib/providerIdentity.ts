/**
 * Como identificar o ambiente de envio na tela. Quem decide é o provedor efetivo: `mock` é simulação (nada sai
 * do sistema), não "sandbox". `sandbox` do /health só vale para o provedor que o /health informa.
 */
export type ProviderEnvironment = 'simulation' | 'sandbox' | 'test_number' | 'live' | 'unconfirmed'

export interface ProviderIdentity {
  name: string
  environment: ProviderEnvironment
  /** Selo curto, em maiúsculas na tela. null = sem selo de ambiente. */
  badge: string | null
  /** Frase para tooltip e leitores de tela. */
  help: string
}

const NAMES: Record<string, string> = { mock: 'Simulação (mock)', d360: '360dialog', meta: 'Meta Cloud API' }

/**
 * `health` é o que o /health diz agora. Se for de outro provedor que o da campanha, o ambiente da campanha
 * não é afirmado.
 */
export function providerIdentity(
  provider: string,
  health?: { provider: string; sandbox: boolean } | null,
): ProviderIdentity {
  const name = NAMES[provider] ?? provider
  if (provider === 'mock') {
    return {
      name,
      environment: 'simulation',
      badge: 'SIMULAÇÃO',
      help: 'Provedor simulado: nenhuma mensagem sai do sistema. Aceite, entrega e leitura são simulados.',
    }
  }
  if (!health || health.provider !== provider) {
    return { name, environment: 'unconfirmed', badge: null, help: `${name}: ambiente não confirmado nesta tela.` }
  }
  if (!health.sandbox) {
    return { name, environment: 'live', badge: null, help: `${name}: mensagens reais para os contatos.` }
  }
  return provider === 'meta'
    ? {
        name,
        environment: 'test_number',
        badge: 'NÚMERO DE TESTE',
        help: 'Número de teste da Meta: nenhuma mensagem sai para clientes.',
      }
    : {
        name,
        environment: 'sandbox',
        badge: 'SANDBOX',
        help: 'Ambiente de teste do provedor: nenhuma mensagem sai para clientes.',
      }
}
