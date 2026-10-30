import { useEffect } from 'react'

interface PageData {
  items: unknown[]
  total: number
  page: number
  page_size: number
}

/** Remover o último item da última página deixaria a lista vazia: volta para a última que existe. */
export function useClampPage(data: PageData | undefined, setPage: (page: number) => void): void {
  useEffect(() => {
    if (data && data.items.length === 0 && data.page > 1) {
      setPage(Math.max(1, Math.ceil(data.total / data.page_size)))
    }
  }, [data, setPage])
}
