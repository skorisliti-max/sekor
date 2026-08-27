import type { ChatMessage } from '@/lib/chat-messages'

export type ThreadLoadingState = 'response' | 'session'

interface SessionResumePendingInput {
  activeSessionId: null | string
  resumeExhausted: boolean
  routeSessionMismatch: boolean
  routedSessionView: boolean
}

export function sessionResumePending({
  activeSessionId,
  resumeExhausted,
  routeSessionMismatch,
  routedSessionView
}: SessionResumePendingInput): boolean {
  return !resumeExhausted && routedSessionView && (routeSessionMismatch || !activeSessionId)
}

export function lastVisibleMessageIsUser(messages: ChatMessage[]): boolean {
  // Allocation-free reverse scan — runs in a hot $messages computed.
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    if (!messages[i].hidden) {
      return messages[i].role === 'user'
    }
  }

  return false
}

export function threadLoadingState(
  loadingSession: boolean,
  hasVisibleMessages: boolean,
  busy: boolean,
  awaitingResponse: boolean,
  lastVisibleIsUser: boolean
): ThreadLoadingState | undefined {
  if (loadingSession && !hasVisibleMessages) {
    return 'session'
  }

  if (busy && awaitingResponse && lastVisibleIsUser) {
    return 'response'
  }

  return undefined
}
