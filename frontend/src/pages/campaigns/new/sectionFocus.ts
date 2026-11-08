import { useEffect } from 'react'

/** Destinos fixos: só existe um assistente por página. */
export const SECTION_IDS = {
  message: 'secao-mensagem',
  contacts: 'secao-contatos',
  variables: 'secao-variaveis',
  header: 'secao-cabecalho',
  buttons: 'secao-botoes',
  validation: 'secao-validacao',
  report: 'secao-relatorio',
  rate: 'campo-ritmo',
  window: 'campo-horario',
  budget: 'campo-teto',
} as const

export type SectionId = (typeof SECTION_IDS)[keyof typeof SECTION_IDS]

const FOCUSABLE = 'input, button, select, textarea, [tabindex]:not([tabindex="-1"])'

/**
 * Leva a pessoa até o destino. Seção com tabIndex recebe o foco (o leitor de tela anuncia o título); grupo de
 * campos passa o foco ao primeiro campo, pronto para editar. Devolve false se o destino ainda não existe.
 */
export function focusSection(id: string): boolean {
  const target = document.getElementById(id)
  if (!target) return false
  const focusable = target.hasAttribute('tabindex')
    ? target
    : (target.querySelector<HTMLElement>(FOCUSABLE) ?? target)
  focusable.focus({ preventScroll: true })
  target.scrollIntoView({ block: 'start' })
  return true
}

/** Foca o destino pedido assim que a tela termina de carregar, uma única vez. */
export function useFocusTarget(target: string | null, ready: boolean, onDone: () => void) {
  useEffect(() => {
    if (!target || !ready) return
    if (focusSection(target)) onDone()
  }, [target, ready, onDone])
}
