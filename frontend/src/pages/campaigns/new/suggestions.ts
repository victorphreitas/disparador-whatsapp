import type { OutcomeType } from '@/api/campaigns'
import { foldHeader } from '@/lib/csv'

export type VariableKeyFormat = 'POSITIONAL' | 'NAMED'

export interface TemplateButtons {
  /** `type` como vem da API (QUICK_REPLY, URL, PHONE_NUMBER). Ausente vale como resposta rápida. */
  buttons: readonly { index: number; text: string; type?: string }[]
}

export interface ButtonSlot {
  index: number
  texts: string[]
  /** null = os textos deste índice pedem desfechos diferentes: fica na heurística do webhook. */
  outcome: OutcomeType | null
  /** Algum botão de resposta rápida deste índice pede descadastramento. Link e ligação não respondem. */
  optOut: boolean
  /** Algum template tem resposta rápida neste índice: só ela volta pelo webhook e pode ser classificada. */
  replyable: boolean
  /** Tipos de ação externa neste índice (URL, PHONE_NUMBER): o clique não gera resposta. */
  external: string[]
}

const EXTERNAL_ACTIONS: Record<string, { badge: string; action: string }> = {
  URL: { badge: 'Link', action: 'abre o link aprovado no template' },
  PHONE_NUMBER: { badge: 'Ligação', action: 'inicia uma ligação para o número aprovado no template' },
}

/** Como explicar uma ação externa; tipo desconhecido não promete nada. */
export function externalAction(type: string) {
  return EXTERNAL_ACTIONS[type] ?? { badge: 'Ação externa', action: 'executa uma ação fora da conversa' }
}

/** Só a resposta rápida recebe payload no envio e volta como resposta (workers/sender.py). */
export function isQuickReply(type: string | undefined): boolean {
  return type === undefined || type.toUpperCase() === 'QUICK_REPLY'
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
  const replyTexts = new Map<number, Set<string>>()
  const externalByIndex = new Map<number, Set<string>>()
  for (const template of templates) {
    for (const { index, text, type } of template.buttons) {
      textsByIndex.set(index, (textsByIndex.get(index) ?? new Set()).add(text))
      if (isQuickReply(type)) replyTexts.set(index, (replyTexts.get(index) ?? new Set()).add(text))
      else externalByIndex.set(index, (externalByIndex.get(index) ?? new Set()).add((type ?? '').toUpperCase()))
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
        // Texto e sugestão seguem iguais: são a assinatura dos botões e o button_outcomes já enviados.
        outcome: outcomes.size === 1 ? [...outcomes][0] : null,
        optOut: [...(replyTexts.get(index) ?? [])].some(isOptOutButton),
        replyable: replyTexts.has(index),
        external: [...(externalByIndex.get(index) ?? [])],
      }
    })
}
