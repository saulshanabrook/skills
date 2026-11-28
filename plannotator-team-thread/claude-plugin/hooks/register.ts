import type { Register } from 'claude-code'

export const register: Register = on => {
  on('session.start', async ($, event, next) => {
    const started = await next(event)
    const thread = await $.env.get('TEAM_INBOX_THREAD')
    if (!thread || !event.isInteractive) return started
    const session = await $.session.id()
    const runner = ['python3', `${$.plugin.root}/scripts/team.py`]
    const target = [thread, '--host', 'claude', '--session', session]
    void (async () => {
      for (;;) {
        let output = ''
        const stream = $.process.spawn({ argv: [...runner, 'wait', ...target, '--await-join'], cwd: event.cwd })
        for await (const piece of stream) {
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
    return started
  })
}
