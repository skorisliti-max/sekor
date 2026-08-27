import { describe, expect, it } from 'vitest'

import type { ChatMessage } from '@/lib/chat-messages'

import { lastVisibleMessageIsUser, sessionResumePending, threadLoadingState } from './thread-loading'

function message(id: string, role: ChatMessage['role'], hidden = false): ChatMessage {
  return {
    id,
    role,
    parts: [{ type: 'text', text: `${role}:${id}` }],
    hidden
  }
}

describe('thread loading state', () => {
  it('returns session when routed session is still hydrating', () => {
    expect(threadLoadingState(true, false, true, true, false)).toBe('session')
  })

  it('keeps a cached transcript visible while its runtime binds', () => {
    expect(threadLoadingState(true, true, false, false, false)).toBeUndefined()
  })

  it('returns response while awaiting an assistant reply to the last visible user message', () => {
    const messages = [message('u1', 'user'), message('a1', 'assistant', true)]

    expect(lastVisibleMessageIsUser(messages)).toBe(true)
    expect(threadLoadingState(false, true, true, true, lastVisibleMessageIsUser(messages))).toBe('response')
  })

  it('does not show response loading when the last visible message is not user-authored', () => {
    const messages = [message('u1', 'user'), message('a1', 'assistant')]

    expect(lastVisibleMessageIsUser(messages)).toBe(false)
    expect(threadLoadingState(false, true, true, true, lastVisibleMessageIsUser(messages))).toBeUndefined()
  })
})

describe('session resume pending state', () => {
  it('stays pending until a routed session has a bound runtime', () => {
    expect(
      sessionResumePending({
        activeSessionId: null,
        resumeExhausted: false,
        routeSessionMismatch: false,
        routedSessionView: true
      })
    ).toBe(true)
  })

  it('ends when the runtime binds or bounded recovery is exhausted', () => {
    expect(
      sessionResumePending({
        activeSessionId: 'runtime-a',
        resumeExhausted: false,
        routeSessionMismatch: false,
        routedSessionView: true
      })
    ).toBe(false)
    expect(
      sessionResumePending({
        activeSessionId: null,
        resumeExhausted: true,
        routeSessionMismatch: false,
        routedSessionView: true
      })
    ).toBe(false)
  })
})
