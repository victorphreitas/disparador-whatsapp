/** Separado do assistente: o logout precisa alcançar estes dados sem carregar a página, que é lazy. */
export const WIZARD_STORAGE_KEY = 'disparador.nova_campanha'

/** O que uma sessão deixa neste navegador. Quem sai por vontade própria não deixa nada para trás. */
export function clearSessionData(): void {
  sessionStorage.removeItem(WIZARD_STORAGE_KEY)
}
