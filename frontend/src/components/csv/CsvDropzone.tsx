import { CircleAlert, FileCheck, FileUp, LoaderCircle } from 'lucide-react'
import { type ChangeEvent, type DragEvent, useId, useRef, useState } from 'react'

import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

export function CsvDropzone({
  onFile,
  selectedName = null,
}: {
  onFile: (file: File) => Promise<void>
  /** Com arquivo carregado, a área vira o estado "selecionado" e continua aceitando outro. */
  selectedName?: string | null
}) {
  const inputId = useId()
  const input = useRef<HTMLInputElement>(null)
  const [error, setError] = useState<string | null>(null)
  const [reading, setReading] = useState(false)

  const accept = async (file: File | undefined) => {
    if (!file) return
    setError(null)
    setReading(true)
    try {
      await onFile(file)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Não foi possível ler o arquivo.')
    } finally {
      setReading(false)
    }
  }

  return (
    <div className="space-y-3">
      {selectedName ? (
        <div
          onDragOver={(event: DragEvent) => event.preventDefault()}
          onDrop={(event: DragEvent) => {
            event.preventDefault()
            void accept(event.dataTransfer.files[0])
          }}
          className="flex flex-wrap items-center gap-3 rounded-lg border border-primary/40 bg-primary/5 p-4"
        >
          {reading ? (
            <LoaderCircle className="size-6 shrink-0 animate-spin text-primary" aria-hidden />
          ) : (
            <FileCheck className="size-6 shrink-0 text-primary" aria-hidden />
          )}
          <div className="min-w-0 flex-1">
            <p className="text-xs text-muted-foreground">Arquivo carregado</p>
            <p className="break-words font-medium">{selectedName}</p>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={reading}
            onClick={() => input.current?.click()}
          >
            Trocar arquivo
          </Button>
        </div>
      ) : (
        <label
          htmlFor={inputId}
          onDragOver={(event: DragEvent) => event.preventDefault()}
          onDrop={(event: DragEvent) => {
            event.preventDefault()
            void accept(event.dataTransfer.files[0])
          }}
          className="grid cursor-pointer place-items-center rounded-lg border border-dashed border-input px-6 py-12 text-center transition-colors hover:bg-accent/50"
        >
          {reading ? (
            <LoaderCircle className="size-6 animate-spin text-primary" aria-hidden />
          ) : (
            <FileUp className="size-6 text-muted-foreground" aria-hidden />
          )}
          <span className="mt-3 font-medium">Escolha ou arraste um arquivo CSV</span>
          <span className="mt-1 text-sm text-muted-foreground">
            Separado por vírgula, ponto e vírgula ou TAB. Até 5 MB e 20.000 linhas.
          </span>
        </label>
      )}
      <input
        ref={input}
        id={inputId}
        type="file"
        accept=".csv,.txt,text/csv"
        aria-label="Arquivo CSV"
        className="sr-only"
        onChange={(event: ChangeEvent<HTMLInputElement>) => {
          void accept(event.target.files?.[0])
          event.target.value = ''
        }}
      />
      {error && (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
    </div>
  )
}
