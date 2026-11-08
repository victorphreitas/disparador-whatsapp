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

/** Por que a linha ficou de fora, em linguagem de quem monta a campanha. */
const REASON_HELP: Record<string, string> = {
  INVALID_PHONE: 'O número não pôde ser lido como um celular válido. Corrija a célula no arquivo.',
  NO_OPT_IN:
    'Sem consentimento para esta campanha: negativa no arquivo, valor não entendido, opt-out ou falta de opt-in no cadastro. A negativa no arquivo não descadastra o contato.',
  SUPPRESSED:
    'O contato está bloqueado para qualquer envio: pediu descadastro ou teve uma falha permanente num envio anterior.',
  DUPLICATE_IN_CAMPAIGN: 'O mesmo telefone aparece mais de uma vez: só a primeira linha entra.',
  TEMPLATE_NOT_FOUND: 'O template indicado na linha não está entre os aprovados.',
  TEMPLATE_NOT_APPROVED: 'O template indicado na linha não está aprovado para envio.',
  TEMPLATE_CATEGORY_UNSUPPORTED: 'A categoria do template não é aceita nas campanhas.',
  PARAM_COUNT_MISMATCH: 'A quantidade de variáveis da linha não é a que o template pede.',
  PARAM_EMPTY: 'Uma variável ficou vazia nesta linha.',
  HEADER_MEDIA_MISSING: 'O cabeçalho da mensagem ficou sem valor ou sem uma URL https válida.',
  FREQUENCY_CAP:
    'O contato recebeu uma mensagem de marketing desta conta há poucos dias, inclusive em campanhas de teste. Ele volta a ser elegível depois do intervalo mínimo.',
}

/**
 * Regras que protegem o contato e a conta. Não são erro do arquivo: dependem do cadastro e de campanhas
 * anteriores. O restante é problema do arquivo ou do mapeamento.
 */
const PROTECTION_CODES: ReadonlySet<string> = new Set(['NO_OPT_IN', 'SUPPRESSED', 'FREQUENCY_CAP'])

/** Aparecem em `by_reason`, mas não impedem o envio da linha. */
const WARNING_CODES: ReadonlySet<string> = new Set(['PARAM_SANITIZED'])

export function reasonLabel(code: string): string {
  return REASON_LABELS[code] ?? code
}

export function reasonHelp(code: string): string | null {
  return REASON_HELP[code] ?? null
}

export function isWarningCode(code: string): boolean {
  return WARNING_CODES.has(code)
}

export function isProtectionCode(code: string): boolean {
  return PROTECTION_CODES.has(code)
}
