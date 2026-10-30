import { Link } from 'react-router-dom'

import { PageHeader } from '@/components/PageHeader'
import { Button } from '@/components/ui/button'

export function NotFoundPage() {
  return (
    <>
      <PageHeader title="Página não encontrada" description="Este endereço não existe no sistema." />
      <Button asChild variant="outline" className="mt-6">
        <Link to="/campanhas">Voltar para Campanhas</Link>
      </Button>
    </>
  )
}
