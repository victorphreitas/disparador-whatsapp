import type { UploadResult } from '@/api/campaigns'
import { maskPhone } from '@/lib/format'

import { isProtectionCode, isWarningCode, reasonLabel } from '../reasons'

export interface ReasonCount {
  code: string
  label: string
  count: number
}

const PHONE_LIKE = /\+?\d[\d\s().-]{5,}\d/g

function toReasons(entries: [string, number][]): ReasonCount[] {
  return entries
    .map(([code, count]) => ({ code, label: reasonLabel(code), count }))
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label, 'pt-BR'))
}

/** Avisos não impedem o envio: ficam fora dos motivos de exclusão. */
export function splitReasons(byReason: UploadResult['by_reason']) {
  const entries = Object.entries(byReason).filter(([, count]) => count > 0)
  return {
    errors: toReasons(entries.filter(([code]) => !isWarningCode(code))),
    warnings: toReasons(entries.filter(([code]) => isWarningCode(code))),
  }
}

/**
 * Separa as exclusões em problemas do arquivo (ou do mapeamento) e proteções de contato, que dependem do
 * cadastro e de campanhas anteriores. Código desconhecido conta como problema do arquivo.
 */
export function groupExclusions(byReason: UploadResult['by_reason']) {
  const { errors } = splitReasons(byReason)
  return {
    file: errors.filter(({ code }) => !isProtectionCode(code)),
    protection: errors.filter(({ code }) => isProtectionCode(code)),
  }
}

/** Uma linha pode ter vários motivos: a soma deles não é o total de ignorados. */
export function hasMultipleReasons({ by_reason: byReason, skipped }: UploadResult): boolean {
  return splitReasons(byReason).errors.reduce((sum, { count }) => sum + count, 0) > skipped
}

/** "opt-in inválido: '5521…'": a mensagem repete a célula, que pode ser um telefone. */
export function maskPhonesIn(message: string): string {
  return message.replace(PHONE_LIKE, (match) => maskPhone(match))
}
