import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import vm from 'node:vm'

// #96432: Group Chat transcript must use owner-aware botRosterMeta, not
// `entry.from.source ? null : allMeta[name]`. Remote/same-name speakers
// otherwise lose or borrow avatars.

const source = readFileSync(new URL('../plugin.js', import.meta.url), 'utf8')

function runtime() {
  const context = {
    atom: value => ({ get: () => value, set: next => { value = next } }),
    jsx: (type, props = {}) => ({ type, props }),
    jsxs: (type, props = {}) => ({ type, props }),
    useQuery: () => ({}),
    useValue: value => (value?.get ? value.get() : value),
    useState: value => [value, () => undefined],
    document: { getElementById: () => null, createElement: () => ({}), head: { appendChild: () => undefined } },
    host: {
      state: {
        connectionId: { get: () => 'local', listen: () => undefined },
        profile: { get: () => 'default', listen: () => undefined }
      },
      request: () => undefined
    },
    sdk: new Proxy({}, { get: () => undefined })
  }
  const code = source
    .replace(/^import \* as sdk from '@hermes\/plugin-sdk'\r?\n/m, '')
    .replace(/^import\s+\{[\s\S]*?\}\s+from '@hermes\/plugin-sdk'\r?\n/m, '')
    .replace(/^import .* from 'react'\r?\n/m, '')
    .replace(/^import .* from 'react\/jsx-runtime'\r?\n/m, '')
    .replace('export default {', 'globalThis.plugin = {')
    .concat('\nglobalThis.__groupTranscriptSpeakerMeta = groupTranscriptSpeakerMeta;\n')
  vm.runInNewContext(code, context)
  return context
}

const localDefault = { name: 'default' }
const remoteDefault = {
  name: 'default',
  connectionId: 'spark',
  connectionLabel: 'spark',
  remoteSource: true,
  sourceScoped: true
}

const allMeta = {
  default: { title: 'Local Default', image: 'local.png' },
  'spark::default': { title: 'Remote Default', image: 'remote.png' }
}

test('user lines have no bot meta', () => {
  const { __groupTranscriptSpeakerMeta: metaFor } = runtime()
  assert.equal(
    metaFor({ from: { kind: 'user', name: 'You' } }, [localDefault, remoteDefault], allMeta),
    null
  )
})

test('a local same-name speaker keeps local meta', () => {
  const { __groupTranscriptSpeakerMeta: metaFor } = runtime()
  const meta = metaFor(
    { from: { kind: 'bot', name: 'default' } },
    [localDefault, remoteDefault],
    allMeta
  )
  assert.equal(meta?.image, 'local.png')
})

test('a remote same-name speaker keeps owner meta instead of null or the local twin', () => {
  const { __groupTranscriptSpeakerMeta: metaFor } = runtime()
  const meta = metaFor(
    { from: { kind: 'bot', name: 'default', source: 'spark' } },
    [localDefault, remoteDefault],
    allMeta
  )
  assert.equal(meta?.image, 'remote.png')
  assert.equal(meta?.title, 'Remote Default')
})
