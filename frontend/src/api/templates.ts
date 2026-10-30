import {
  keepPreviousData,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'

import { api } from './client'
import type { components } from './schema'

export type Template = components['schemas']['TemplateOut']
export type TemplateDetail = components['schemas']['TemplateDetailOut']
export type Provider = components['schemas']['Provider']
export type TemplateStatus = components['schemas']['TemplateStatus']
export type HeaderType = components['schemas']['HeaderType']
export type PreviewIn = components['schemas']['PreviewIn']

const TEMPLATES_KEY = ['templates']

export function useTemplates() {
  return useQuery({
    queryKey: TEMPLATES_KEY,
    queryFn: ({ signal }) => api.get('/templates', { signal }),
  })
}

export function useApprovedTemplates(provider: Provider | undefined) {
  return useQuery({
    queryKey: [...TEMPLATES_KEY, 'approved', provider],
    queryFn: ({ signal }) =>
      api.get('/templates', { query: { status: 'APPROVED', provider }, signal }),
    enabled: provider !== undefined,
  })
}

/** `issues` só vem no detalhe: a lista não diz se o template tem recurso que o disparador não envia. */
export function useTemplateDetails(templates: readonly Template[]) {
  return useQueries({
    queries: templates.map(({ id }) => ({
      queryKey: [...TEMPLATES_KEY, id, 'detail'],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        api.get('/templates/{template_id}', { path: { template_id: id }, signal }),
    })),
    combine: (results) => ({
      details: results.flatMap((result) => (result.data ? [result.data] : [])),
      isPending: results.some((result) => result.isPending),
      isError: results.some((result) => result.isError),
    }),
  })
}

export function useSyncTemplates() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => api.post('/templates/sync'),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: TEMPLATES_KEY }),
  })
}

/** Query, não mutation: o POST só calcula, e a chave descarta respostas de valores antigos. */
export function useTemplatePreview(templateId: number, body: PreviewIn) {
  return useQuery({
    queryKey: [...TEMPLATES_KEY, templateId, 'preview', body],
    queryFn: ({ signal }) =>
      api.post('/templates/{template_id}/preview', {
        path: { template_id: templateId },
        body,
        signal,
      }),
    placeholderData: keepPreviousData,
  })
}
