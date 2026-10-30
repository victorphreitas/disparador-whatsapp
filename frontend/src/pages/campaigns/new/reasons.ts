/** Textos dos códigos de `by_reason` (app/services/campaign_recipients.py). */
const REASON_LABELS: Record<string, string> = {
  INVALID_PHONE: 'Telefone inválido',
  NO_OPT_IN: 'Sem opt-in',
  SUPPRESSED: 'Na lista de supressão',
  DUPLICATE_IN_CAMPAIGN: 'Repetido no arquivo',
  TEMPLATE_NOT_FOUND: 'Template não encontrado',
  TEMPLATE_NOT_APPROVED: 'Template não aprovado',
  TEMPLATE_CATEGORY_UNSUPPORTED: 'Categoria de template não suportada',
  PARAM_COUNT_MISMATCH: 'Variáveis não batem com o template',
  PARAM_EMPTY: 'Variável vazia',
  HEADER_MEDIA_MISSING: 'Cabeçalho sem valor válido',
  FREQUENCY_CAP: 'Recebeu marketing recentemente',
  PARAM_SANITIZED: 'Texto ajustado (espaços e quebras de linha)',
}

/** Aparecem em `by_reason`, mas não impedem o envio da linha. */
const WARNING_CODES: ReadonlySet<string> = new Set(['PARAM_SANITIZED'])

export function reasonLabel(code: string): string {
  return REASON_LABELS[code] ?? code
}

export function isWarningCode(code: string): boolean {
  return WARNING_CODES.has(code)
}
