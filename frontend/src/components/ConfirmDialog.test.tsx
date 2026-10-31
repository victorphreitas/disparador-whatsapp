import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ConfirmDialog } from './ConfirmDialog'

const props = {
  onOpenChange: vi.fn(),
  title: 'Cancelar a campanha?',
  description: 'Não pode ser retomada.',
  confirmLabel: 'Cancelar campanha',
}

const confirmButton = () => screen.getByRole('button', { name: 'Cancelar campanha' })

describe('ConfirmDialog', () => {
  it('dois cliques antes de `pending` chegar confirmam uma vez', () => {
    const onConfirm = vi.fn()
    render(<ConfirmDialog {...props} open onConfirm={onConfirm} />)

    fireEvent.click(confirmButton())
    fireEvent.click(confirmButton())

    expect(onConfirm).toHaveBeenCalledTimes(1)
  })

  it('depois que a operação acaba, dá para tentar de novo', () => {
    const onConfirm = vi.fn()
    const dialog = (pending: boolean) => (
      <ConfirmDialog {...props} open pending={pending} onConfirm={onConfirm} />
    )
    const { rerender } = render(dialog(false))

    fireEvent.click(confirmButton())
    rerender(dialog(true))
    rerender(dialog(false))
    fireEvent.click(confirmButton())

    expect(onConfirm).toHaveBeenCalledTimes(2)
  })

  it('fechar e abrir de novo libera a confirmação', () => {
    const onConfirm = vi.fn()
    const dialog = (open: boolean) => <ConfirmDialog {...props} open={open} onConfirm={onConfirm} />
    const { rerender } = render(dialog(true))

    fireEvent.click(confirmButton())
    rerender(dialog(false))
    rerender(dialog(true))
    fireEvent.click(confirmButton())

    expect(onConfirm).toHaveBeenCalledTimes(2)
  })
})
