import {
  keepPreviousData,
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'

import { api } from './client'
import type { components, operations } from './schema'

export type Contact = components['schemas']['ContactOut']
export type OptInStatus = components['schemas']['OptInStatus']
export type ImportResult = components['schemas']['ImportOut']
export type ImportIssue = components['schemas']['ImportIssue']
export type Suppression = components['schemas']['SuppressionOut']
export type SuppressionReason = components['schemas']['SuppressionReason']
export type SuppressionBody = components['schemas']['SuppressionIn']

/** Vai como JSON dentro do multipart, por isso não aparece no schema gerado. */
export interface ImportMappingBody {
  phone_col: string
  name_col: string | null
  opt_in_col: string | null
  attribute_cols: string[]
}

type ContactFilters = NonNullable<operations['list_contacts_contacts_get']['parameters']['query']>
type SuppressionFilters = NonNullable<
  operations['list_suppressions_suppressions_get']['parameters']['query']
>

const CONTACTS_KEY = ['contacts']
const SUPPRESSIONS_KEY = ['suppressions']

// O filtro "suprimidos" e a lista de supressões leem os dois lados: qualquer escrita invalida ambos.
function invalidateContactData(queryClient: QueryClient) {
  return Promise.all([
    queryClient.invalidateQueries({ queryKey: CONTACTS_KEY }),
    queryClient.invalidateQueries({ queryKey: SUPPRESSIONS_KEY }),
  ])
}

export function useContacts(filters: ContactFilters) {
  return useQuery({
    queryKey: [...CONTACTS_KEY, filters],
    queryFn: ({ signal }) => api.get('/contacts', { query: filters, signal }),
    placeholderData: keepPreviousData,
  })
}

export function useOptOutContact() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (contactId: number) =>
      api.post('/contacts/{contact_id}/opt-out', { path: { contact_id: contactId } }),
    onSuccess: () => invalidateContactData(queryClient),
  })
}

export function useImportContacts() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ file, mapping }: { file: File; mapping: ImportMappingBody }) => {
      const form = new FormData()
      form.append('file', file)
      form.append('mapping', JSON.stringify(mapping))
      return api.post('/contacts/import', { form })
    },
    onSuccess: () => invalidateContactData(queryClient),
    meta: { silent: true },
  })
}

export function useSuppressions(filters: SuppressionFilters) {
  return useQuery({
    queryKey: [...SUPPRESSIONS_KEY, filters],
    queryFn: ({ signal }) => api.get('/suppressions', { query: filters, signal }),
    placeholderData: keepPreviousData,
  })
}

export function useAddSuppression() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: SuppressionBody) => api.post('/suppressions', { body }),
    onSuccess: () => invalidateContactData(queryClient),
    meta: { silent: true },
  })
}

export function useRemoveSuppression() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (suppressionId: number) =>
      api.delete('/suppressions/{suppression_id}', { path: { suppression_id: suppressionId } }),
    onSuccess: () => invalidateContactData(queryClient),
  })
}
