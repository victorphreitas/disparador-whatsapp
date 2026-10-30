const STORAGE_KEY = 'disparador.access_token'

let token: string | null = localStorage.getItem(STORAGE_KEY)

export function getToken(): string | null {
  return token
}

export function setToken(next: string | null): void {
  token = next
  if (next === null) localStorage.removeItem(STORAGE_KEY)
  else localStorage.setItem(STORAGE_KEY, next)
}
