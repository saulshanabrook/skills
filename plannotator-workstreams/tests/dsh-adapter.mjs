import assert from 'node:assert/strict'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'
import { setTimeout as delay } from 'node:timers/promises'
import adapter from '../src/plannotator_workstreams/dsh.cjs'

async function until(predicate) {
  for (let i = 0; i < 200; i++) {
    if (predicate()) return
    await delay(20)
  }
  assert.fail('Timed out waiting for adapter event')
}

test('DSH Slow guard, root registration, pause, idle delivery and exact claim', async t => {
  // A dsh-tui overlay row would replace the profile's entire config, including resume.
  assert.doesNotMatch(readFileSync(new URL('../src/plannotator_workstreams/dsh.patch.yml', import.meta.url), 'utf8'), /id: dsh-tui/)
  const state = mkdtempSync(join(tmpdir(), 'dsh-test-'))
  const thread = 'msg_01MARRWMP8RMM5HBYHNCJS1J92'
  const roster = join(state, 'plannotator-workstreams', thread)
  const member = join(roster, 'dsh', 'root')
  const enabled = join(member, 'enabled')
  const log = join(state, 'log')
  const cli = join(state, 'cli')
  mkdirSync(roster, {recursive:true})
  const prior = process.env
  process.env = {...prior, XDG_STATE_HOME: state, WORKSTREAM_DSH_THREAD: thread,
    WORKSTREAM_DSH_CLI: cli, WORKSTREAM_DSH_SESSION: 'root'}
  let dispose, shell
  t.after(() => {
    dispose?.()
    process.env = prior
    rmSync(state, {recursive:true, force:true})
  })
  writeFileSync(cli, `#!/bin/sh
set -eu
cd "$XDG_STATE_HOME"
test "$DSH_WORKSTREAM_ROOT" = root
test "$DSH_SESSION_ID" = root
test "$WORKSTREAM_DSH_PID" = ${process.pid}
echo "$@" >> log
if [ ! -e "$1-once" ]; then touch "$1-once"; exit 1; fi
if [ "$1" = wait ]; then
  if [ ! -e sent ]; then
    touch sent
    echo '{"token":"batch","text":"peer"}'
  else
    sleep 1
  fi
fi
`, {mode:0o700})
  const hooks = {}, messages = [], warnings = []
  let models = []
  adapter.apply({
    on(name, fn) { hooks[name] = fn },
    get(name) { return name === 'llm' ? {listModels: async () => models} : {register(v) {shell = v}} },
    effect(fn) {dispose = fn()},
    logger: {warn: m => warnings.push(m)}
  })
  const route = {provider:'luminal', model:'deepseek-slow'}
  let calls = 0
  const dispatch = async opts => Array.fromAsync(hooks['llm/stream'](opts, function* () { calls++; yield 1 }))
  await assert.rejects(dispatch(route))
  models = [{id:route.model}]
  await assert.rejects(dispatch({...route, model:'deepseek-fast'}))
  await assert.rejects(dispatch({...route, provider:'other'}))
  assert.equal(calls, 0)
  assert.deepEqual(await dispatch(route), [1])
  const agent = {id:'root',session:{header:{id:'root',parentSession:'rewound'}},status:'busy',followup: m => messages.push(m)}
  const child = {...agent,session:{header:{id:'root', parentSession:'parent',origin:'subagent',delegationDepth:1}}}
  const create = a => hooks['agent/created']({agent:a})
  create(child)
  create({id:'wrong',session:{header:{id:'wrong'}}})
  assert.equal(shell, undefined)
  create(agent)
  assert.deepEqual(shell.resolve({agent:child}), {})
  assert.equal(shell.resolve({agent}).DSH_WORKSTREAM_ROOT, 'root')
  mkdirSync(member, {recursive:true})
  writeFileSync(join(member,'registration.json'), '{}')
  await delay(80)
  assert.equal(existsSync(log), false)
  writeFileSync(enabled, '')
  await until(() => existsSync(join(state,'sent')))
  assert.match(warnings.shift(), /wait failed/)
  const activity = join(member,'activity.json')
  assert.equal(JSON.parse(readFileSync(activity)).status, 'working')
  rmSync(enabled)
  agent.status = 'idle'
  hooks['agent/status']({agent,status:'idle'})
  await delay(80)
  assert.equal(messages.length, 0)
  assert.equal(JSON.parse(readFileSync(activity)).status, 'working')
  const second = {...child, id:'second'}
  create(second)
  hooks['agent/status']({agent:child,status:'idle'})
  assert.equal(JSON.parse(readFileSync(activity)).status, 'working')
  hooks['agent/disposed']({agent:second})
  assert.equal(JSON.parse(readFileSync(activity)).status, 'idle')
  hooks['agent/status']({agent:child,status:'busy'})
  assert.equal(JSON.parse(readFileSync(activity)).status, 'working')
  hooks['agent/status']({agent:child,status:'idle'})
  assert.equal(JSON.parse(readFileSync(activity)).status, 'idle')
  writeFileSync(enabled, '')
  await until(() => messages.length)
  assert.equal(messages[0].role, 'user')
  assert.deepEqual(messages[0].source, {kind:'plannotator-workstreams', form:'relay'})
  const claim = hooks['agent/inbox/claimed']
  hooks['agent/inbox/discarded']({agent,message:messages[0]})
  assert.match(warnings.pop(), /discarded/)
  hooks['agent/inbox/inserted']({agent,message:messages[0]})
  hooks['agent/status']({agent,status:'idle'})
  assert.equal(messages.length, 1)
  hooks['agent/inbox/discarded']({agent,message:messages[0]})
  assert.match(warnings.pop(), /discarded/)
  claim({agent:child,message:messages[0]})
  claim({agent,message:{id:'unrelated'}})
  await delay(80)
  assert.doesNotMatch(readFileSync(log,'utf8'), /ack/)
  hooks['agent/status']({agent,status:'idle'})
  assert.equal(JSON.parse(readFileSync(activity)).status, 'idle')
  assert.equal(messages.length, 2)
  claim({agent,message:messages[0]})
  claim({agent,message:messages[1]})
  await until(() => (readFileSync(log,'utf8').match(/--token batch/g) || []).length === 2)
  assert.match(warnings.shift(), /ack failed/)
  hooks['agent/disposed']({agent})
  const reopened = {...agent}
  rmSync(enabled)
  create(reopened)
  assert.deepEqual(shell.resolve({agent}), {})
  assert.equal(shell.resolve({agent:reopened}).DSH_WORKSTREAM_ROOT, 'root')
  hooks['agent/disposed']({agent:reopened})
  assert.equal(existsSync(activity), false)
  assert.equal(messages.length, 2)
  assert.deepEqual(warnings, [])
})
