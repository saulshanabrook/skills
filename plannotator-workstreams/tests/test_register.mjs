import assert from 'node:assert/strict'
import { setImmediate as nextTick } from 'node:timers/promises'
import test from 'node:test'
import { register } from '../hooks/register.ts'

function session({ pathMatch, fallback, env = {} } = {}) {
  const hooks = new Map()
  const calls = []
  const logs = []
  const prompts = []
  const result = (exitCode, stdout = '') => ({ exitCode, stdout, stderr: '' })
  let waits = 0
  register((event, handler) => hooks.set(event, handler))
  const engine = {
    session: { id: async () => 'session-id' },
    env: { get: async name => env[name] },
    ui: { log: line => logs.push(line) },
    prompt: { submit: async ({ text }) => prompts.push(text) },
    process: {
      async run(argv) {
        calls.push(argv)
        if (argv[0] === '/usr/bin/which') {
          return pathMatch ? result(0, pathMatch + '\n') : result(1)
        }
        if (argv[0] === '/bin/test') {
          return result(argv[2] === fallback ? 0 : 1)
        }
        assert.equal(argv[0], pathMatch ?? fallback)
        assert.ok(argv[1] === 'subscriptions' || argv[1] === 'ack')
        return result(0, argv[1] === 'subscriptions' ? '["msg_test"]' : '')
      },
      async *spawn({ argv }) {
        calls.push(argv)
        assert.equal(argv[0], pathMatch ?? fallback)
        assert.equal(argv[1], 'wait')
        if (waits++ === 0) {
          yield { stream: 'stdout', text: '{"text":"review please","token":"msg_notice"}\n' }
        }
      },
    },
  }
  const dispatch = (event, payload) => hooks.get(event)(engine, payload, async () => 'continued')
  return { calls, logs, prompts, dispatch }
}

test('uses the PATH entry point for subscriptions, delivery, and acknowledgment', async () => {
  const pathMatch = '/custom tools/bin/workstream-thread'
  const { calls, logs, prompts, dispatch } = session({ pathMatch })
  assert.equal(await dispatch('session.start', { isInteractive: true }), 'continued')
  await nextTick()
  assert.deepEqual(prompts, ['review please'])
  assert.ok(calls.some(argv => argv.join(' ') ===
    `${pathMatch} ack msg_test --host claude --session session-id --token msg_notice`))
  assert.equal(await dispatch('turn.complete', {}), 'continued')
  await nextTick()
  assert.equal(calls.filter(argv => argv[0] === '/usr/bin/which').length, 1)
  assert.equal(calls.filter(argv => argv[0] === pathMatch && argv[1] === 'subscriptions').length, 2)
  assert.deepEqual(logs, [])
})

test('uses the uv tool bin hierarchy when PATH omits the command', async () => {
  const home = '/Users/example data'
  for (const [env, directory] of [
    [{ HOME: home }, `${home}/.local/bin`],
    [{ HOME: home, XDG_DATA_HOME: '/example/share' }, '/example/share/../bin'],
    [{ HOME: home, XDG_DATA_HOME: '/example/share', XDG_BIN_HOME: '/chosen/bin' }, '/chosen/bin'],
    [{ HOME: home, XDG_BIN_HOME: '/chosen/bin', UV_TOOL_BIN_DIR: '/uv/bin' }, '/uv/bin'],
  ]) {
    const fallback = `${directory}/workstream-thread`
    const { calls, logs, prompts, dispatch } = session({ env, fallback })
    await dispatch('session.start', { isInteractive: true })
    await nextTick()
    assert.deepEqual(calls[1], ['/bin/test', '-f', fallback, '-a', '-x', fallback])
    assert.equal(calls[2][0], fallback)
    assert.deepEqual(prompts, ['review please'])
    assert.deepEqual(logs, [])
  }
})

test('reports the missing command once and lets Claude continue', async () => {
  const { calls, logs, dispatch } = session({ env: { HOME: '/Users/example' } })
  assert.equal(await dispatch('session.start', { isInteractive: true }), 'continued')
  assert.equal(await dispatch('turn.complete', {}), 'continued')
  assert.equal(await dispatch('turn.complete', {}), 'continued')
  assert.equal(calls.length, 3)
  assert.equal(logs.length, 1)
  assert.match(logs[0], /install workstream-thread and add it to PATH/)
})

test('uses Homebrew when PATH and the uv tool directory omit the command', async () => {
  const fallback = '/opt/homebrew/bin/workstream-thread'
  const { calls, logs, prompts, dispatch } = session({ env: { HOME: '/Users/example' }, fallback })
  await dispatch('session.start', { isInteractive: true })
  await nextTick()
  assert.deepEqual(calls[1], [
    '/bin/test', '-f', '/Users/example/.local/bin/workstream-thread', '-a', '-x',
    '/Users/example/.local/bin/workstream-thread',
  ])
  assert.deepEqual(calls[2], ['/bin/test', '-f', fallback, '-a', '-x', fallback])
  assert.equal(calls[3][0], fallback)
  assert.deepEqual(prompts, ['review please'])
  assert.deepEqual(logs, [])
})

test('leaves a non-interactive session alone', async () => {
  const { calls, logs, dispatch } = session()
  assert.equal(await dispatch('session.start', { isInteractive: false }), 'continued')
  assert.equal(await dispatch('turn.complete', {}), 'continued')
  assert.deepEqual(calls, [])
  assert.deepEqual(logs, [])
})

import './dsh-adapter.mjs'
