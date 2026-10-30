import type { OutcomeType } from '@/api/campaigns'
import { foldHeader } from '@/lib/csv'

export type VariableKeyFormat = 'POSITIONAL' | 'NAMED'

export interface TemplateButtons {
  buttons: readonly { index: number; text: string }[]
}

export interface ButtonSlot {
  index: number
  texts: string[]
  /** null = os textos deste índice pedem desfechos diferentes: fica na heurística do webhook. */
  outcome: OutcomeType | null
  /** Algum texto deste índice é pedido de descadastramento. */
  optOut: boolean
}

const TEMPLATE_ALIASES = ['template', 'modelo']
const LANGUAGE_ALIASES = ['idioma', 'language', 'lingua']
const MEDIA_ALIASES = ['imagemurl', 'imageurl', 'imagem', 'image', 'midia', 'media', 'mediaurl', 'videourl', 'documentourl']

// Mesmas palavras do opt-out por texto (OPT_OUT_KEYWORDS).
const OPT_OUT_WORDS = /\b(parar|sair|stop|cancelar|descadastrar)\b/
const REJECTION_WORDS = /\bnao\b/
const PHOTO_WORDS = /foto/

function foldText(text: string): string {
  return text
    .normalize('NFKD')
    .replace(/\p{M}/gu, '')
    .toLowerCase()
}

function findHeader(headers: readonly string[], aliases: readonly string[]): string | null {
  return headers.find((header) => aliases.includes(foldHeader(header))) ?? null
}

export function suggestTemplateColumns(headers: readonly string[]) {
  return {
    column: findHeader(headers, TEMPLATE_ALIASES),
    languageColumn: findHeader(headers, LANGUAGE_ALIASES),
  }
}

export function suggestMediaColumn(headers: readonly string[]): string | null {
  return findHeader(headers, MEDIA_ALIASES)
}

/** {{1}} → coluna var1 (ou 1); {{nome}} → coluna com o nome da variável. Sem par, não sugere. */
export function suggestVariableColumn(
  key: string,
  format: VariableKeyFormat,
  headers: readonly string[],
): string | null {
  const aliases = format === 'POSITIONAL' ? [`var${key}`, `variavel${key}`, key] : [foldHeader(key)]
  return findHeader(headers, aliases)
}

export function isOptOutButton(text: string): boolean {
  return OPT_OUT_WORDS.test(foldText(text))
}

export function suggestOutcome(text: string): OutcomeType {
  const folded = foldText(text)
  if (isOptOutButton(text)) return 'opt_out'
  if (REJECTION_WORDS.test(folded)) return 'rejection'
  if (PHOTO_WORDS.test(folded)) return 'photos'
  return 'interest'
}

/**
 * button_outcomes é por índice e por campanha, mas cada template tem seus botões. Com vários templates,
 * o mesmo índice pode ser "Não, obrigado" num e "Parar promoções" noutro: nesse caso não há desfecho único.
 */
export function buildButtonSlots(templates: readonly TemplateButtons[]): ButtonSlot[] {
  const textsByIndex = new Map<number, Set<string>>()
  for (const template of templates) {
    for (const { index, text } of template.buttons) {
      textsByIndex.set(index, (textsByIndex.get(index) ?? new Set()).add(text))
    }
  }
  return [...textsByIndex.entries()]
    .sort(([a], [b]) => a - b)
    .map(([index, textSet]) => {
      const texts = [...textSet]
      const outcomes = new Set(texts.map(suggestOutcome))
      return {
        index,
        texts,
        outcome: outcomes.size === 1 ? [...outcomes][0] : null,
        optOut: texts.some(isOptOutButton),
      }
    })
}
