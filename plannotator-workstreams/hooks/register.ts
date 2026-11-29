import type { CoreEngineInterface, Register } from 'claude-code'

async function subscribe($: CoreEngineInterface, running: Set<string>) {
  const session = await $.session.id()
  const runner = ['python3', `${$.plugin.root}/scripts/team.py`]
  const host = ['--host', 'claude', '--session', session]
  const found = await $.process.run([...runner, 'subscriptions', ...host])
  if (found.exitCode !== 0) throw new Error(found.stderr)
  for (const thread of JSON.parse(found.stdout) as string[]) {
    const key = `${session}/${thread}`
    if (running.has(key)) continue
    running.add(key)
    const target = [thread, ...host]
    void (async () => {
      for (;;) {
        let output = ''
        for await (const piece of $.process.spawn({ argv: [...runner, 'wait', ...target] })) {
          if (piece.stream === 'stdout') output += piece.text
          else if (piece.text.trim()) $.ui.log(piece.text, { to: 'debug' })
        }
        if (!output.trim()) return
        const batch = JSON.parse(output)
        await $.prompt.submit({ text: batch.text })
        const ack = await $.process.run([...runner, 'ack', ...target, '--token', batch.token])
        if (ack.exitCode !== 0) throw new Error(ack.stderr)
      }
    })().catch(err => $.ui.log(`Shared Inbox watcher stopped: ${err}`, { to: 'debug' }))
      .finally(() => running.delete(key))
  }
}

export const register: Register = on => {
  const running = new Set<string>()
  let interactive = false

  on('session.start', async ($, event, next) => {
    const started = await next(event)
    interactive = event.isInteractive
    if (interactive) await subscribe($, running)
    return started
  })
  on('turn.complete', async ($, event, next) => {
    if (interactive && !event.agentId) await subscribe($, running)
    return next(event)
  })
}
