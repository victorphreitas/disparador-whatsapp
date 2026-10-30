import { CircleAlert } from 'lucide-react'

import { useTemplatePreview } from '@/api/templates'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Skeleton } from '@/components/ui/skeleton'
import { WhatsAppBubble } from '@/components/WhatsAppBubble'
import { useDebouncedValue } from '@/hooks/useDebouncedValue'

import type { LivePreviewInput } from '../templateMapping'

function PreviewBubble({ input }: { input: LivePreviewInput }) {
  const body = useDebouncedValue(input.body)
  const preview = useTemplatePreview(input.template.id, body)
  const errors = preview.data?.errors ?? []

  return (
    <div className="space-y-2">
      <div className="wa-wallpaper flex justify-end rounded-lg px-4 py-6">
        {preview.data ? (
          <WhatsAppBubble {...preview.data.preview} />
        ) : (
          <Skeleton className="h-32 w-full" />
        )}
      </div>
      {preview.isError && (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertDescription>{preview.error.message}</AlertDescription>
        </Alert>
      )}
      {errors.length > 0 && (
        <ul aria-label="Pendências da 1ª linha" className="space-y-1 text-xs text-muted-foreground">
          {errors.map((error) => (
            <li key={error}>{error}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

export function LivePreview({ input }: { input: LivePreviewInput | null }) {
  return (
    <section aria-label="Prévia da mensagem" className="space-y-2 rounded-lg border bg-card p-4">
      <h2 className="font-medium">Prévia da 1ª linha</h2>
      {input ? (
        <PreviewBubble key={input.template.id} input={input} />
      ) : (
        <p className="text-sm text-muted-foreground">
          Escolha o template para ver como a mensagem vai ficar.
        </p>
      )}
    </section>
  )
}
