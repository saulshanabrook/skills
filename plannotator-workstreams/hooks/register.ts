import type { CoreEngineInterface, Register } from 'claude-code'

async function findRunner($: CoreEngineInterface) {
  const match = await $.process.run(['/usr/bin/which', 'workstream-thread'])
  if (match.exitCode === 0 && match.stdout.trim()) return match.stdout.trim()

  // Match uv's executable directory precedence without starting uv on a wake.
  const toolBin = await $.env.get('UV_TOOL_BIN_DIR')
  const xdgBin = await $.env.get('XDG_BIN_HOME')
  const xdgData = await $.env.get('XDG_DATA_HOME')
  const home = await $.env.get('HOME')
  const directory = toolBin || xdgBin || (xdgData && `${xdgData}/../bin`) || (home && `${home}/.local/bin`)
  if (!directory) return null

  const candidate = `${directory}/workstream-thread`
  const executable = await $.process.run(['/bin/test', '-f', candidate, '-a', '-x', candidate])
  return executable.exitCode === 0 ? candidate : null
}

async function subscribe($: CoreEngineInterface, running: Set<string>, runner: string) {
  const session = await $.session.id()
  const host = ['--host', 'claude', '--session', session]
  const found = await $.process.run([runner, 'subscriptions', ...host])
  if (found.exitCode !== 0) throw new Error(found.stderr)
  for (const thread of JSON.parse(found.stdout) as string[]) {
    const key = `${session}/${thread}`
    if (running.has(key)) continue
    running.add(key)
    const target = [thread, ...host]
    void (async () => {
      for (;;) {
        let output = ''
        for await (const piece of $.process.spawn({ argv: [runner, 'wait', ...target] })) {
          if (piece.stream === 'stdout') output += piece.text
          else if (piece.text.trim()) $.ui.log(piece.text, { to: 'debug' })
        }
        if (!output.trim()) return
        const batch = JSON.parse(output)
        await $.prompt.submit({ text: batch.text })
        const ack = await $.process.run([runner, 'ack', ...target, '--token', batch.token])
        if (ack.exitCode !== 0) throw new Error(ack.stderr)
      }
    })().catch(err => $.ui.log(`Shared Inbox watcher stopped: ${err}`, { to: 'debug' }))
      .finally(() => running.delete(key))
  }
}

export const register: Register = on => {
  const running = new Set<string>()
  let runner: string | null = null

  on('session.start', async ($, event, next) => {
    const started = await next(event)
    runner = event.isInteractive ? await findRunner($) : null
    if (runner) {
      await subscribe($, running, runner)
    } else if (event.isInteractive) {
      $.ui.log('Workstreams: install workstream-thread with uv tool install -e ~/.agents/skills/plannotator-workstreams --managed-python --python 3.15.2, then restart or reload the plugin.')
    }
    return started
  })
  on('turn.complete', async ($, event, next) => {
    if (runner && !event.agentId) await subscribe($, running, runner)
    return next(event)
  })
}
