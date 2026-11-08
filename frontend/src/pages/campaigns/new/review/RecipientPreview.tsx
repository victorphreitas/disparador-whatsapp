import { ChevronLeft, ChevronRight, CircleAlert, Shuffle } from 'lucide-react'
import { useState } from 'react'

import { useRecipientPreview } from '@/api/campaigns'
import { ApiError } from '@/api/client'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { WhatsAppBubble } from '@/components/WhatsAppBubble'
import { maskPhone } from '@/lib/format'

import { isWarningCode, reasonLabel } from '../reasons'
import { maskPhonesIn } from '../validation/report'
import { parsePreview, RANDOM_SAMPLE, randomIndices } from './recipientPreview'

function previewErrorText(error: Error): string {
  if (error instanceof ApiError && error.code === 'recipient_not_found') {
    return 'Este destinatário não está mais na lista. Valide de novo na etapa anterior.'
  }
  return error.message
}

function RecipientCard({ campaignId, index }: { campaignId: number; index: number }) {
  const recipient = useRecipientPreview(campaignId, index)

  if (recipient.isPending) return <Skeleton className="h-48 w-full" />
  if (recipient.isError) {
    return (
      <Alert variant="destructive">
        <CircleAlert aria-hidden />
        <AlertDescription>{previewErrorText(recipient.error)}</AlertDescription>
      </Alert>
    )
  }

  const { contact, template_name: template, language, validation_errors: issues } = recipient.data
  const preview = parsePreview(recipient.data.preview)
  return (
    <article className="space-y-2 rounded-lg border bg-card p-3">
      <dl className="grid gap-x-4 text-sm sm:grid-cols-3">
        <div>
          <dt className="text-xs text-muted-foreground">Nome</dt>
          <dd>{contact.name ?? 'Sem nome'}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">Telefone</dt>
          <dd className="font-mono text-xs">{maskPhone(contact.phone_e164)}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">Template</dt>
          <dd>
            {template} ({language})
          </dd>
        </div>
      </dl>
      {preview ? (
        <div className="wa-wallpaper flex justify-end rounded-lg px-4 py-6">
          <WhatsAppBubble {...preview} />
        </div>
      ) : (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertDescription>Não foi possível exibir a prévia desta mensagem.</AlertDescription>
        </Alert>
      )}
      {issues.length > 0 && (
        <ul className="text-xs text-muted-foreground">
          {issues.map(({ code, message }) => (
            <li key={`${code}-${message}`}>
              {isWarningCode(code) ? 'Aviso' : 'Erro'}: {reasonLabel(code)}. {maskPhonesIn(message)}
            </li>
          ))}
        </ul>
      )}
    </article>
  )
}

export function RecipientPreview({
  campaignId,
  total,
  onEditMessage,
}: {
  campaignId: number
  total: number
  /** Volta à seção da mensagem na Tela 2, sem perder o que já foi escolhido. */
  onEditMessage?: () => void
}) {
  const [index, setIndex] = useState(0)
  const [sample, setSample] = useState<number[] | null>(null)
  // Revalidar pode encurtar a lista enquanto a tela guarda um índice antigo.
  const current = Math.max(0, Math.min(index, total - 1))

  if (total === 0) {
    return <p className="text-sm text-muted-foreground">Nenhum destinatário válido para mostrar.</p>
  }

  return (
    <section aria-label="Preview por destinatário" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-medium">Preview por destinatário</h2>
        <div className="flex flex-wrap gap-2">
          {onEditMessage && (
            <Button variant="outline" size="sm" onClick={onEditMessage}>
              Alterar mensagem
            </Button>
          )}
          <Button variant="outline" size="sm" onClick={() => setSample(randomIndices(total, RANDOM_SAMPLE))}>
            <Shuffle aria-hidden />
            Ver {RANDOM_SAMPLE} aleatórios
          </Button>
        </div>
      </div>

      {sample ? (
        <>
          <div className="space-y-3">
            {sample.map((position) => (
              <RecipientCard key={position} campaignId={campaignId} index={position} />
            ))}
          </div>
          <Button variant="outline" size="sm" onClick={() => setSample(null)}>
            Voltar à navegação
          </Button>
        </>
      ) : (
        <>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="icon"
              aria-label="Destinatário anterior"
              disabled={current === 0}
              onClick={() => setIndex(current - 1)}
            >
              <ChevronLeft aria-hidden />
            </Button>
            <span className="text-sm tabular-nums" aria-live="polite">
              {(current + 1).toLocaleString('pt-BR')} de {total.toLocaleString('pt-BR')}
            </span>
            <Button
              variant="outline"
              size="icon"
              aria-label="Próximo destinatário"
              disabled={current === total - 1}
              onClick={() => setIndex(current + 1)}
            >
              <ChevronRight aria-hidden />
            </Button>
          </div>
          <RecipientCard campaignId={campaignId} index={current} />
        </>
      )}
    </section>
  )
}
