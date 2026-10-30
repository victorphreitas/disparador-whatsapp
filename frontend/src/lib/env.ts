const DEFAULT_POLL_INTERVAL_MS = 5000

export const env = {
  apiUrl: (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(/\/+$/, ''),
  appName: import.meta.env.VITE_APP_NAME ?? 'Disparador WhatsApp · Cluster',
  pollIntervalMs: Number(import.meta.env.VITE_POLL_INTERVAL_MS) || DEFAULT_POLL_INTERVAL_MS,
}
