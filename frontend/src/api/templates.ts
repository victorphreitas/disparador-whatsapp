import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'
import type { components } from './schema'

export type Template = components['schemas']['TemplateOut']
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
