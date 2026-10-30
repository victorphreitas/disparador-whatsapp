export type OptInCategory = 'authorized' | 'denied' | 'empty' | 'unknown'

export interface OptInGroup {
  category: OptInCategory
  count: number
  /** Até 3 valores como vieram no arquivo. */
  examples: string[]
}

export interface OptInSummary {
  total: number
  /** Na ordem de exibição. */
  groups: OptInGroup[]
}

// Mesmas listas de parse_opt_in (backend/app/services/csv_import.py).
const AUTHORIZED: ReadonlySet<string> = new Set([
  'sim',
  's',
  'yes',
  'y',
  '1',
  'true',
  'x',
  'opt-in',
  'optin',
  'opt in',
])
const DENIED: ReadonlySet<string> = new Set(['nao', 'n', 'no', '0', 'false'])

const CATEGORIES: readonly OptInCategory[] = ['authorized', 'denied', 'empty', 'unknown']
const MAX_EXAMPLES = 3
const MAX_EXAMPLE_LENGTH = 30
const PHONE_LIKE = /(\d\D?){6,}/

/** Só o que o arquivo diz: quem decide a linha é a validação da API. */
export const OPT_IN_TEXTS: Record<OptInCategory, { label: string; effect: string }> = {
  authorized: {
    label: 'Com opt-in indicado no arquivo',
    effect:
      'Pode gravar o opt-in no cadastro global e seguir para as demais regras, exceto se o contato tiver opt-out ou estiver na lista de supressão.',
  },
  denied: {
    label: 'Com negativa indicada no arquivo',
    effect:
      'A linha será bloqueada nesta campanha, mesmo que o contato já tenha opt-in. O cadastro não muda e isto não descadastra o contato.',
  },
  empty: {
    label: 'Sem informação no arquivo',
    effect:
      'Não concede nem revoga. A linha só será válida se o contato já tiver opt-in registrado.',
  },
  unknown: {
    label: 'Valor desconhecido',
    effect:
      'A linha será bloqueada, mesmo que o contato já tenha opt-in. O cadastro não muda.',
  },
}

export const OPT_IN_LIMITS: readonly string[] = [
  'supressões cadastradas',
  'consentimento histórico completo',
  'duplicidades resolvidas pelo backend',
  'outras regras da validação oficial',
]

/** Minúsculas e sem acento, como `_fold` no backend: "NÃO " → "nao". */
function foldOptIn(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .normalize('NFKD')
    .replace(/\p{M}/gu, '')
}

export function classifyOptIn(value: string | null | undefined): OptInCategory {
  const folded = foldOptIn(value ?? '')
  if (!folded) return 'empty'
  if (AUTHORIZED.has(folded)) return 'authorized'
  return DENIED.has(folded) ? 'denied' : 'unknown'
}

/** O painel nunca mostra telefone, nem se a coluna errada for escolhida. */
function isDisplayable(value: string): boolean {
  return value.length > 0 && !PHONE_LIKE.test(value)
}

/** Previsão pelo arquivo. O resultado oficial é o relatório do backend, que conhece o cadastro. */
export function summarizeOptIn(
  headers: readonly string[],
  rows: readonly string[][],
  column: string | null,
): OptInSummary {
  const index = column === null ? -1 : headers.indexOf(column)
  const groups = new Map(
    CATEGORIES.map((category) => [category, { count: 0, examples: new Set<string>() }]),
  )
  for (const row of rows) {
    const value = index < 0 ? '' : (row[index] ?? '').trim()
    const group = groups.get(classifyOptIn(value))
    if (!group) continue
    group.count += 1
    if (group.examples.size < MAX_EXAMPLES && isDisplayable(value)) {
      group.examples.add(value.slice(0, MAX_EXAMPLE_LENGTH))
    }
  }
  return {
    total: rows.length,
    groups: CATEGORIES.map((category) => {
      const { count, examples } = groups.get(category) ?? { count: 0, examples: new Set() }
      return { category, count, examples: [...examples] }
    }),
  }
}
