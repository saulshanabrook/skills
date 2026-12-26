// Loaded only in a Workstreams pane. Keep native Plannotator replies separate
// from the journal wait. A normal DSH background job wakes even on empty exit.
const { execFile } = require("node:child_process");
const { randomUUID } = require("node:crypto");
const { existsSync, watch } = require("node:fs");
const { homedir } = require("node:os");
const { join, dirname } = require("node:path");

exports.name = "plannotator-workstreams";

function isRoot(agent) {
  const h = agent?.session?.header;
  return h && h.id === agent.id && !h.parentSession && !h.delegationDepth &&
    h.origin !== "subagent" && /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(h.id);
}

function subscribe(agent, thread, warn) {
  const sid = agent.id;
  const dir = join(process.env.XDG_STATE_HOME || join(homedir(), ".local/state"),
    "plannotator-workstreams", thread, "dsh", sid);
  const enabled = join(dir, "enabled");
  const env = { ...process.env, WORKSTREAM_DSH_PID: String(process.pid), DSH_SESSION_ID: sid, DSH_WORKSTREAM_ROOT: sid };
  const cli = env.WORKSTREAM_DSH_CLI || "workstream-thread";
  let observer, child, pending, closed = false;

  function stop() {
    closed = true;
    observer?.close();
    child?.kill();
    process.off("exit", stop);
  }

  function fail(message) {
    stop();
    warn(message);
  }

  function pump() {
    if (closed || !pending || pending.sent || agent.status !== "idle" || !existsSync(enabled)) return;
    pending.sent = true;
    try {
      agent.followup({
        id: pending.id, role: "user", source: { kind: "user" },
        content: [{ type: "text", text: pending.text }],
      });
    } catch {
      fail("DSH rejected the peer wake. The cursor is still pending.");
    }
  }

  // One outstanding wait or acknowledgement. Re-arm only after the agent
  // takes the exact message. A crash before that leaves the batch retrievable.
  function run(action, ...extra) {
    const args = [action, thread, "--host", "dsh", "--session", sid, ...extra];
    child = execFile(cli, args, { env }, (error, stdout) => {
      child = undefined;
      if (closed) return;
      if (error) return fail("Workstreams " + action + " failed. Check registration and resume.");
      if (action === "ack") {
        pending = undefined;
      } else if (stdout.trim()) {
        try {
          const { token, text } = JSON.parse(stdout);
          if (!token || typeof token !== "string" || !text || typeof text !== "string") throw Error();
          pending = { token, text, id: randomUUID(), sent: false };
        } catch {
          return fail("Invalid Workstreams wait receipt.");
        }
      }
      arm();
    });
  }

  function arm() {
    if (closed || child) return;
    if (!existsSync(join(dir, "registration.json"))) return;
    if (pending) pump();
    else if (existsSync(enabled)) run("wait");
  }

  // Register before checking present state. The overlay creates the roster
  // before launch, even when the session and its registration are both new.
  const roster = dirname(dirname(dir));
  observer = watch(roster, { recursive: true }, (_, file) => {
    if (!file || join(roster, file) === enabled || join(roster, file) === join(dir, "registration.json")) arm();
  });
  observer.on("error", () => fail("Cannot monitor Workstreams pause state."));
  process.once("exit", stop);
  arm();
  return {
    stop, pump,
    discard(message) {
      if (pending?.sent && pending.id === message?.id && !child)
        warn("Peer wake discarded. Requeue it or reopen this session to recover the pending batch.");
    },
    claim(message) {
      if (!closed && !child && pending?.sent && pending.id === message?.id)
        run("ack", "--token", pending.token);
    },
  };
}

exports.apply = function apply(ctx) {
  const { WORKSTREAM_DSH_THREAD: thread, WORKSTREAM_DSH_SESSION: expected } = process.env;
  if (!/^msg_[A-Z0-9]{26}$/.test(thread)) throw Error("Missing Workstreams thread");
  let root, seat, bound = expected;
  // Covers title calls and spawned agents as well as foreground turns.
  ctx.on("llm/stream", (options, next) => {
    if (options.provider !== "luminal" || options.model !== "deepseek-slow")
      throw Error("Workstreams requires luminal/deepseek-slow. Check the DSH selection and resume route.");
    return (async function* () {
      const models = await ctx.get("llm").listModels("luminal");
      if (!models.some(m => m.id === "deepseek-slow")) throw Error("Cannot verify Luminal Slow");
      yield* next();
    })();
  });

  ctx.on("agent/created", ({ agent }) => {
    if (root || !isRoot(agent) || (bound && bound !== agent.id)) return;
    const first = !seat;
    root = agent;
    bound = agent.id;
    const shell = ctx.get("shellEnv");
    if (!shell) throw Error("Workstreams requires the DSH shell environment service");
    if (first) shell.register({
      name: "workstreams",
      variables: { DSH_WORKSTREAM_ROOT: { description: "Root session for Workstreams commands" } },
      resolve: ({ agent: caller }) => caller === root && isRoot(caller)
        ? { DSH_WORKSTREAM_ROOT: caller.id } : {},
    });
    seat = subscribe(agent, thread, message => ctx.logger.warn(message));
  });
  ctx.on("agent/status", ({ agent, status }) => {
    if (agent === root && status === "idle") seat?.pump();
  });
  ctx.on("agent/inbox/claimed", ({ agent, message }) => {
    if (agent === root) seat?.claim(message);
  });
  ctx.on("agent/inbox/discarded", ({ agent, message }) => {
    if (agent === root) seat?.discard(message);
  });
  ctx.on("agent/disposed", ({ agent }) => {
    if (agent === root) {
      seat.stop();
      root = undefined;
    }
  });
  ctx.effect(() => () => seat?.stop());
};
