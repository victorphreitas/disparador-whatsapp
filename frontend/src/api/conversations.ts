import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'
import type { components, operations } from './schema'

export type Conversation = components['schemas']['ConversationOut']
export type InboxMessage = components['schemas']['MessageOut']
export type MessageAttribution = components['schemas']['MessageAttribution']
export type AttributionCampaign = components['schemas']['AttributionCampaign']
export type AttributionReview = components['schemas']['AttributionReviewIn']

type ConversationFilters = NonNullable<
  operations['list_conversations_conversations_get']['parameters']['query']
>

const CONVERSATIONS_KEY = ['conversations']
/** A Inbox atualiza sozinha; a única mutação é a revisão da atribuição de uma resposta. */
const REFRESH_MS = 15_000

export function useConversations(filters: ConversationFilters) {
  return useQuery({
    queryKey: [...CONVERSATIONS_KEY, filters],
    queryFn: ({ signal }) => api.get('/conversations', { query: filters, signal }),
    placeholderData: keepPreviousData,
    refetchInterval: REFRESH_MS,
  })
}

export function useConversationMessages(conversationId: number | null, page = 1) {
  return useQuery({
    queryKey: [...CONVERSATIONS_KEY, conversationId, 'messages', page],
    queryFn: ({ signal }) =>
      api.get('/conversations/{conversation_id}/messages', {
        path: { conversation_id: conversationId as number },
        query: { page, page_size: 50 },
        signal,
      }),
    enabled: conversationId !== null,
    placeholderData: keepPreviousData,
    refetchInterval: REFRESH_MS,
  })
}

/** Admin, analista ou operador: confirma ou rejeita a atribuição sugerida (auditado no backend). */
export function useReviewAttribution() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ messageId, body }: { messageId: number; body: AttributionReview }) =>
      api.post('/messages/{message_id}/attribution', { path: { message_id: messageId }, body }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY })
      void queryClient.invalidateQueries({ queryKey: ['campaigns'] })
    },
    meta: { silent: true },
  })
}
