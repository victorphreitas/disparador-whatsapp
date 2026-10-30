import { zodResolver } from '@hookform/resolvers/zod'
import { LoaderCircle } from 'lucide-react'
import { useForm } from 'react-hook-form'
import { toast } from 'sonner'
import { z } from 'zod'

import { ApiError } from '@/api/client'
import { useAddSuppression } from '@/api/contacts'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

import { SUPPRESSION_REASONS } from './labels'

const suppressionSchema = z.object({
  phone: z.string().trim().min(1, 'Informe o telefone.'),
  reason: z.enum(['manual', 'opt_out', 'marketing_opt_out', 'undeliverable']),
  note: z.string().trim().max(500, 'Use no máximo 500 caracteres.'),
})

type SuppressionValues = z.infer<typeof suppressionSchema>

function SuppressionForm({ onDone }: { onDone: () => void }) {
  const form = useForm<SuppressionValues>({
    resolver: zodResolver(suppressionSchema),
    defaultValues: { phone: '', reason: 'manual', note: '' },
  })
  const add = useAddSuppression()

  const handleSubmit = (values: SuppressionValues) =>
    add.mutate(
      { ...values, note: values.note || null },
      {
        onSuccess: () => {
          toast.success('Número na lista de supressão.')
          onDone()
        },
        onError: (error) => {
          const message = error instanceof ApiError ? error.message : 'Não foi possível salvar.'
          form.setError('phone', { message })
        },
      },
    )

  return (
    <Form {...form}>
      <form noValidate onSubmit={form.handleSubmit(handleSubmit)} className="space-y-4">
        <FormField
          control={form.control}
          name="phone"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Telefone</FormLabel>
              <FormControl>
                <Input placeholder="(21) 98765-4321" autoFocus {...field} />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="reason"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Motivo</FormLabel>
              <Select value={field.value} onValueChange={field.onChange}>
                <FormControl>
                  <SelectTrigger className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                </FormControl>
                <SelectContent>
                  {Object.entries(SUPPRESSION_REASONS).map(([value, label]) => (
                    <SelectItem key={value} value={value}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="note"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Observação (opcional)</FormLabel>
              <FormControl>
                <Input {...field} />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <DialogFooter>
          <Button type="submit" disabled={add.isPending}>
            {add.isPending && <LoaderCircle className="animate-spin" aria-hidden />}
            Adicionar
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

export function AddSuppressionDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Adicionar à lista de supressão</DialogTitle>
          <DialogDescription>
            O número deixa de receber mensagens em qualquer campanha.
          </DialogDescription>
        </DialogHeader>
        <SuppressionForm onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  )
}
