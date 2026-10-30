import { PageHeader } from '@/components/PageHeader'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'

import { ContactsTab } from './ContactsTab'
import { SuppressionsTab } from './SuppressionsTab'

export function ContactsPage() {
  return (
    <>
      <PageHeader title="Contatos" description="Base de contatos, opt-in e supressões." />
      <Tabs defaultValue="contacts" className="rise mt-6" style={{ animationDelay: '80ms' }}>
        <TabsList>
          <TabsTrigger value="contacts">Contatos</TabsTrigger>
          <TabsTrigger value="suppressions">Supressões</TabsTrigger>
        </TabsList>
        <TabsContent value="contacts" className="pt-3">
          <ContactsTab />
        </TabsContent>
        <TabsContent value="suppressions" className="pt-3">
          <SuppressionsTab />
        </TabsContent>
      </Tabs>
    </>
  )
}
