import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import vm from 'node:vm'

// Activity toasts are OPT-IN: by default new bot activity only sets the
// unread badge — host.notify fires only when the 'activity-toasts' pref is
// enabled. A busy roster (cron runs, bot-to-bot chatter) must not firehose
// the user with notifications out of the box.

const source = readFileSync(new URL('../plugin.js', import.meta.url), 'utf8')

function loadTracker(toastsEnabled) {
  const start = source.indexOf('const rosterWatermarks = new Map()')
  const end = source.indexOf('/** Last good cron list', start)
  // The tracker keys watermarks off the REAL botActivitySession helper
  // (defined later in plugin.js) — extract it so the harness can't drift.
  const helperStart = source.indexOf('function botActivitySession(')
  const helperEnd = source.indexOf('/** Bots that are working', helperStart)
  assert.ok(helperStart >= 0 && helperEnd > helperStart, 'botActivitySession must remain extractable')
  const notifications = []
  const context = {
    pluginCtx: null,
    atom: initial => {
      let value = initial
      return { get: () => value, set: next => { value = next } }
    },
    host: { notify: params => notifications.push(params) },
    $selectedBot: { get: () => 'default' },
    $botMeta: { get: () => ({}) },
    $botUnread: (() => {
      let value = {}
      return { get: () => value, set: next => { value = next } }
    })(),
    botRosterMeta: (bot, meta) => meta?.[bot.name] || null,
    botSelectionKey: bot => bot.name,
    displayName: bot => bot.name
  }
  const section = source
    .slice(helperStart, helperEnd)
    .concat('\n', source.slice(start, end))
    .concat('\nglobalThis.__t = { trackInboundActivity, $activityToasts, setActivityToasts };\n')
  vm.runInNewContext(section, context, { filename: 't.js' })
  if (toastsEnabled) {
    context.__t.$activityToasts.set(true)
  }
  return { ...context.__t, notifications, $botUnread: context.$botUnread }
}

function rosterAt(ts) {
  return [{ name: 'researcher', last_session: { last_active: ts, preview: 'Message from writer: hi' } }]
}

test('default: new activity sets unread badge but never toasts', () => {
  const t = loadTracker(false)
  t.trackInboundActivity(rosterAt(100)) // seeding poll
  t.trackInboundActivity(rosterAt(200)) // activity moved past watermark
  assert.equal(t.$botUnread.get().researcher, true, 'unread badge must still be set')
  assert.equal(t.notifications.length, 0, 'no toast by default')
})

test('opt-in: enabling the pref restores per-activity toasts', () => {
  const t = loadTracker(true)
  t.trackInboundActivity(rosterAt(100))
  t.trackInboundActivity(rosterAt(200))
  assert.equal(t.notifications.length, 1)
  assert.match(t.notifications[0].title, /New message for researcher/)
})

test('a bot discovered after the first poll seeds without a false unread badge', () => {
  const t = loadTracker(false)
  const first = rosterAt(100)
  const late = ts => ({ name: 'late-arrival', last_session: { last_active: ts, preview: 'existing history' } })

  t.trackInboundActivity(first)
  t.trackInboundActivity([...first, late(300)])
  assert.equal(t.$botUnread.get()['late-arrival'], undefined, 'discovery must not treat history as new activity')

  t.trackInboundActivity([...first, late(400)])
  assert.equal(t.$botUnread.get()['late-arrival'], true, 'activity after discovery must still mark the bot unread')
})

test('watermark survives a temporary roster absence: only newer activity badges on return', () => {
  // A bot missing from one poll must not lose its watermark — otherwise its
  // return would re-badge the entire gap as unread.
  const newer = loadTracker(false)
  newer.trackInboundActivity(rosterAt(100)) // poll 1: present, seeds
  assert.equal(newer.$botUnread.get().researcher, undefined)
  newer.trackInboundActivity([]) // poll 2: absent from the roster
  newer.trackInboundActivity(rosterAt(300)) // poll 3: back with newer activity
  assert.equal(newer.$botUnread.get().researcher, true, 'genuinely newer activity on return must mark unread')

  const older = loadTracker(false)
  older.trackInboundActivity(rosterAt(500)) // poll 1: present, seeds
  older.trackInboundActivity([]) // poll 2: absent
  older.trackInboundActivity(rosterAt(500)) // poll 3: back, equal timestamp
  older.trackInboundActivity(rosterAt(400)) // poll 4: stale snapshot behind the kept watermark
  assert.equal(
    older.$botUnread.get().researcher,
    undefined,
    'an equal or older last_active on return must stay quiet'
  )
})

test('pref defaults OFF and persists via ctx.storage under activity-toasts', () => {
  const t = loadTracker(false)
  assert.equal(t.$activityToasts.get(), false, 'default must be off')
  assert.match(
    source.slice(source.indexOf('function setActivityToasts('), source.indexOf('/** Detect new inbound activity')),
    /storage\?\.set\?\.\('activity-toasts', enabled\)/
  )
  assert.match(source, /storage\?\.get\?\.\('activity-toasts'\)/)
})

test('Bot Chat opens pass the exported 60-second hydration budget', () => {
  assert.match(source, /sdk\.BOT_CHAT_SESSION_HYDRATION_TIMEOUT_MS/)
  assert.match(source, /hydrationTimeoutMs,/)
})

test('activity in the hidden canonical Bot Chat still badges (the "6d ago" class)', () => {
  // The canonical Bot Chat is hidden from session lists, so last_session
  // never advances when a DM lands there — only canonical_session does.
  const t = loadTracker(false)
  const at = ts => [
    {
      name: 'researcher',
      last_session: { last_active: 100, preview: 'ancient scratch chat' },
      canonical_session: { last_active: ts, preview: 'Message from writer: hi' }
    }
  ]
  t.trackInboundActivity(at(150)) // seeding poll
  t.trackInboundActivity(at(250)) // Bot Chat got a DM; last_session unchanged
  assert.equal(t.$botUnread.get().researcher, true, 'hidden Bot Chat activity must set unread')
})
