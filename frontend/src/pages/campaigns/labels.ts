import type { CampaignStatus, RecipientStatus } from '@/api/campaigns'

export const CAMPAIGN_STATUS_BADGES: Record<CampaignStatus, { label: string; className: string }> = {
  draft: { label: 'Rascunho', className: 'bg-stone-200 text-stone-800' },
  scheduled: { label: 'Agendada', className: 'bg-sky-100 text-sky-900' },
  running: { label: 'Em andamento', className: 'bg-emerald-100 text-emerald-900' },
  paused: { label: 'Pausada', className: 'bg-amber-100 text-amber-900' },
  completed: { label: 'Concluída', className: 'bg-primary text-primary-foreground' },
  cancelled: { label: 'Cancelada', className: 'bg-red-100 text-red-900' },
}

/** Status fora desta lista (versão nova do backend) não quebra a tela: aparece pelo próprio código. */
export function campaignStatusBadge(status: string): { label: string; className: string } {
  return (
    CAMPAIGN_STATUS_BADGES[status as CampaignStatus] ?? {
      label: `Status não reconhecido (${status})`,
      className: 'bg-stone-200 text-stone-800',
    }
  )
}

// "Aceita" é o que a API confirma ao devolver o wamid: não é entrega. Entrega e leitura vêm do webhook.
export const RECIPIENT_STATUS_LABELS: Record<RecipientStatus, string> = {
  draft: 'Válido, não iniciado',
  skipped: 'Ignorado',
  queued: 'Na fila',
  sending: 'Enviando',
  sent: 'Aceita pelo provedor',
  delivered: 'Entregue',
  read: 'Lida',
  failed: 'Falha definitiva',
  deferred: 'Adiada',
  suppressed: 'Suprimido',
  cancelled: 'Cancelada',
  unknown: 'Resultado desconhecido',
  expired: 'Prazo encerrado',
}

/** Só os status que costumam gerar dúvida. */
export const RECIPIENT_STATUS_HELP: Partial<Record<RecipientStatus, string>> = {
  sent: 'O provedor aceitou a mensagem, mas ainda não confirmou a entrega ao contato.',
  failed: 'Esta mensagem não será enviada de novo. Veja o motivo na aba Falhas.',
  deferred:
    'O WhatsApp limitou este contato. O sistema tenta de novo uma única vez, após pelo menos 24 horas.',
  suppressed:
    'Bloqueado antes do envio: número na lista de supressão ou sem opt-in no momento do envio.',
  unknown:
    'O provedor pode ter aceitado a mensagem, mas não houve confirmação. Não haverá reenvio automático; a conciliação depende do webhook.',
  expired:
    'O prazo final da campanha venceu antes do envio. Esta mensagem não sai mais; tentativas e erros anteriores ficam registrados.',
}

/** Valor do filtro de destinatários que mostra todos os status. */
export const ALL_RECIPIENT_STATUSES = 'all'
