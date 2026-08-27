import assert from 'node:assert/strict'
import test from 'node:test'

import { botProfileIdentity, slugifyProfileName } from '../profile-name.mjs'

test('CJK bot names produce a valid profile slug and retain their display name', () => {
  assert.deepEqual(botProfileIdentity('小助手', ''), {
    slug: 'u5c0f-u52a9-u624b',
    title: '小助手'
  })
  assert.deepEqual(botProfileIdentity('test机器人', ''), {
    slug: 'test-u673a-u5668-u4eba',
    title: 'test机器人'
  })
})

test('ASCII slugs keep the existing identity and explicit titles still win', () => {
  assert.deepEqual(botProfileIdentity('inbox-triage', ''), {
    slug: 'inbox-triage',
    title: ''
  })
  assert.deepEqual(botProfileIdentity('小助手', 'Research'), {
    slug: 'u5c0f-u52a9-u624b',
    title: 'Research'
  })
})

test('names without letters or numbers remain invalid', () => {
  assert.equal(slugifyProfileName('   '), '')
  assert.equal(slugifyProfileName('***'), '')
})
