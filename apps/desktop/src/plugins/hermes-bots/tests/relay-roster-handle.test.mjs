import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import vm from 'node:vm'

const source = readFileSync(new URL('../plugin.js', import.meta.url), 'utf8')

// The relay roster row's handle must be the mention tag — the same slug
// autocomplete inserts and sender attribution stamps — not the raw
// default→hermes fallback. Extract the REAL chain (mentionNameForms →
// botFriendlyNames → botMentionTag → botHandle) so the harness cannot drift.
function loadChain() {
  const pieces = ['function aliasIdentityFor(', 'function mentionNameForms(', 'function botFriendlyNames(', 'function botMentionTag(', 'function botHandle(']
  let code = ''
  for (const start of pieces) {
    const from = source.indexOf(start)
    assert.notEqual(from, -1, `missing ${start}`)
    const end = source.indexOf('\n}', from) + 2
    code += source.slice(from, end) + '\n'
  }
  // aliasIdentityFor consults the module-scope alias index; an empty Map
  // (its cold state) short-circuits it to null, which is exactly the
  // no-alias-configured case these tests model.
  const context = { $botMeta: undefined, aliasRouteIndex: new Map(), host: { state: {} } }
  vm.createContext(context)
  vm.runInContext(`${code}\nglobalThis.__tag = botMentionTag; globalThis.__handle = botHandle`, context)
  return { tag: context.__tag, handle: context.__handle }
}

test('a renamed default profile gets its display_name slug as the roster handle', () => {
  const { tag } = loadChain()
  assert.equal(tag({ name: 'default', display_name: 'CTO' }), 'cto')
})

test('an unrenamed default profile keeps the canonical hermes handle', () => {
  const { tag } = loadChain()
  assert.equal(tag({ name: 'default' }), 'hermes')
})

test('a profile renamed "Hermes" cannot claim the reserved @hermes alias', () => {
  const { tag } = loadChain()
  // mentionNameForms drops reserved tokens, so the tag falls back to the
  // canonical profile handle instead of impersonating the default.
  assert.equal(tag({ name: 'researcher', display_name: 'Hermes' }), 'researcher')
})

test('relayAgentsOn builds rows through the mention tag, not the raw handle', () => {
  const from = source.indexOf('async function relayAgentsOn(')
  assert.notEqual(from, -1)
  const body = source.slice(from, source.indexOf('\n}', from))
  assert.match(body, /handle: botMentionTag\(profile\)/, 'relay rows must carry the mention tag')
})
