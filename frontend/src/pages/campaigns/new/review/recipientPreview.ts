import type { WhatsAppBubbleProps } from '@/components/WhatsAppBubble'

export const RANDOM_SAMPLE = 5

/** Índices sem repetição, em ordem. Com menos válidos que o pedido, vêm todos. */
export function randomIndices(total: number, count: number, random: () => number = Math.random): number[] {
  const pool = Array.from({ length: total }, (_, index) => index)
  const size = Math.min(count, total)
  for (let index = 0; index < size; index += 1) {
    const other = index + Math.floor(random() * (total - index))
    ;[pool[index], pool[other]] = [pool[other], pool[index]]
  }
  return pool.slice(0, size).sort((a, b) => a - b)
}

function isHeader(value: unknown): value is WhatsAppBubbleProps['header'] {
  if (value === null || value === undefined) return true
  const header = value as { type?: unknown; value?: unknown }
  return (
    typeof header.type === 'string' && (header.value === null || typeof header.value === 'string')
  )
}

/** `preview` é genérico na API: fora do formato esperado, a tela avisa em vez de quebrar. */
export function parsePreview(preview: Record<string, unknown>): WhatsAppBubbleProps | null {
  const { header, body, footer, buttons } = preview
  const validFooter = footer === null || footer === undefined || typeof footer === 'string'
  const validButtons =
    buttons === undefined ||
    (Array.isArray(buttons) && buttons.every((button) => typeof button === 'string'))
  if (typeof body !== 'string' || !isHeader(header) || !validFooter || !validButtons) return null
  return { header, body, footer: footer as string | null | undefined, buttons: buttons as string[] | undefined }
}
