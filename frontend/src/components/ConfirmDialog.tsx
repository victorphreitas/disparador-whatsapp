import { LoaderCircle } from 'lucide-react'
import { type ReactNode, useEffect, useRef } from 'react'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

interface ConfirmDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description: ReactNode
  confirmLabel: string
  cancelLabel?: string
  /** Só para ações que não destroem nada, como retomar. */
  confirmVariant?: 'default' | 'destructive'
  pending?: boolean
  onConfirm: () => void
  /** Detalhes que não cabem num parágrafo (listas, erro da última tentativa), entre o texto e os botões. */
  children?: ReactNode
}

export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel,
  cancelLabel = 'Cancelar',
  confirmVariant = 'destructive',
  pending = false,
  onConfirm,
  children,
}: ConfirmDialogProps) {
  // Dois cliques no mesmo instante chegam aqui antes de `pending` desabilitar o botão.
  const confirmed = useRef(false)
  useEffect(() => {
    if (!pending) confirmed.current = false
  }, [pending, open])

  const confirm = () => {
    if (confirmed.current) return
    confirmed.current = true
    onConfirm()
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        {children}
        <DialogFooter>
          <Button variant="outline" disabled={pending} onClick={() => onOpenChange(false)}>
            {cancelLabel}
          </Button>
          <Button variant={confirmVariant} disabled={pending} onClick={confirm}>
            {pending && <LoaderCircle className="animate-spin" aria-hidden />}
            {confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
