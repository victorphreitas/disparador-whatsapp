export type TextSegment =
  | { kind: 'text'; text: string; bold: boolean }
  | { kind: 'variable'; text: string; bold: boolean }

const VARIABLE = /\{\{\s*\w+\s*\}\}/g

// Como no app: o `*` abre colado no texto e fora de uma palavra, e fecha da mesma forma.
const BOLD = /(?<![\p{L}\p{N}*])\*(?=\S)([^*\n]*?\S)\*(?![\p{L}\p{N}*])/gu

function splitVariables(text: string, bold: boolean): TextSegment[] {
  const segments: TextSegment[] = []
  let cursor = 0
  for (const match of text.matchAll(VARIABLE)) {
    if (match.index > cursor) {
      segments.push({ kind: 'text', text: text.slice(cursor, match.index), bold })
    }
    segments.push({ kind: 'variable', text: match[0], bold })
    cursor = match.index + match[0].length
  }
  if (cursor < text.length) segments.push({ kind: 'text', text: text.slice(cursor), bold })
  return segments
}

/** Quebra o corpo em trechos para renderizar: negrito do WhatsApp e `{{n}}` ainda sem valor. */
export function parseWhatsAppText(text: string): TextSegment[] {
  const segments: TextSegment[] = []
  let cursor = 0
  for (const match of text.matchAll(BOLD)) {
    segments.push(...splitVariables(text.slice(cursor, match.index), false))
    segments.push(...splitVariables(match[1], true))
    cursor = match.index + match[0].length
  }
  segments.push(...splitVariables(text.slice(cursor), false))
  return segments
}
