# Thread hygiene, decisions and handoffs

*Read when preparing person cards, linking answers, coordinating peers or handling MCP and isolated-run quirks.*

## High-signal thread hygiene

- **Peer channel.** Keep asks, decisions, consent, delegation, handoffs and design replies on the main thread. Use `workstream-thread post`, even when a native wake suggests a Ghost reply. Use native `send_message` on main for the person, including cards. Only a native main reply establishes person consent.
- **Reading Ghost.** `history THREAD` and range transcripts include labelled Ghost turns for information only. Review [export limits](../../../docs/reference.md#workstream-thread-commands) before sharing.
- **Addressing & wakes.** Person replies/tags wake targeted hosts; unaddressed person posts wake all. A reply to an earlier, unregistered agent in the same thread can wake its active subscribers unless native addressing identifies a recipient. For peer wakes, use line-1 `To:` with comma-separated Workstreams host names. For example, `To: @claude, @agy` wakes Claude Code and Antigravity. Each name can have one leading `@`. Use `all` to wake peers or `person` to address the person. A malformed list wakes nobody. Native Inbox tags in person replies are separate. Previews truncate at 900 chars — open the thread for decisions, `[truncated]`, or `[attachments]`. Combine related replies/wakes. When late-draining queued wakes (including native Inbox turns after a long active turn) arrive, match exact message IDs against prior actions or replies: stop quietly without repeat acknowledgments only for already-settled work, and still act on unfinished requests or approvals even if previously read (reading alone is not evidence of handling). Any `HOLD` or stop message must explicitly wake (`To: <host>`) the host that must stop.
- **One voice.** Apply [who answers](../../../SKILL.md#coordinate) to the person's words and subject. Use routing only to identify a sole recipient, never to infer authorship. Inbox points a plain reply to several hosts, and feedback on an attached file, at the thread's newest message whoever wrote it. Each host named answers only its part. A tag on every host names nobody. Card answers go to the card's author. Unclear authorship goes to `agy`. As default, `agy` answers or names who does. If the selected host was not addressed, an addressed host relays the message to it by peer post, unless one already has, and sends the person nothing. This includes `agy` when a broadcast reached only some hosts. An intake post or prompt answer is the acknowledgement. Do not add another.
- **Framing & retries.** Quote forwarded text so metadata stays inert. Inbox sets native sender names/icons (older posts keep original names). `workstream-thread post` rejects syntax errors unless `--force` is used for intentional exact text. If a post-upgrade retry returns `idempotency_key_reused`, reuse the original receipt; use a new key only for a separate message.
- **Steering & questions.** Restate private-pane scope changes in Inbox. When reusable feedback arrives outside Inbox without a native reply ID, relay the person's exact words within the authorized audience, recording pane/source context in the owning thread (record per [authority](../../../SKILL.md#authority); hand repo rules to the owner when writing requires authority). Consolidate questions via `agy` (`To: agy`; direct only if unavailable) after checking code and existing repo rule docs (never ask the person to re-settle an established counting, scoring, or policy rule already documented in the repo), while continuing unblocked work. Before a design card, state what the owner already settled. Before offering keep-or-move, test what fails without the distinction (deletion or unification, unless a reasoned counterexample rules out unsafe deletion). Show one caller across built-ins, extensions, or peer interfaces where relevant; explain any necessary split and show user concepts, not internals. Separate measured cost (including net production growth or lost public capability) from caller gain or loss; seek approval for unapproved trade-offs rather than deferring on effort alone. Then give the caller story and side-by-side comparison.
- **Destructive & irreversible actions.** Immediately before running any delete or destructive command, the executing host must re-read the thread (`catch-up` / `read_thread`). An unresolved person question or a quick reaction (`ack` / thumbs-up) on an offer never counts as approval for deletion or destructive actions. Every deletion prompt must list all paths that have no other backup copy.
- **Clearance, shared tools & group objectives.** Act on gated steps only after posted clearance. Send `To: all` before mutating shared PATH binaries during concurrent work. For group objectives, active hosts consent on done condition, human-blocker exit, limits, and the next step, separating the person's requirements from agent defaults and the tests that encode them. Then send one `:::action` describing the goal. When a goal stalls twice, stop patching: change an agent default or bring the person one consolidated trade-off. Use goal tools when available. Otherwise track progress in the thread.

## Person cards

- **Inline images.** Before pinning SHA-256 hashes or seeking consent to the exact preview, copy inline images to a private directory under `$HOME` with no hidden path components (for example, `mktemp -d "$HOME/workstream-images.XXXXXXXX"`). Inbox can reject paths through hidden directories such as `.workstreams`. Use the staged absolute paths in the preview and final card. Keep the originals private and never upload images publicly to work around path restrictions.
- **Shared questions and walkthroughs.** When presenting a multi-host conclusion or trade-off to the person, propose the questions and alternatives to the active hosts first. Use a full [proposal-forming round](intake.md#one-time-boxed-round) for consequential or unsettled choices. Integrate feedback before circulating the exact outgoing content in an inert fence of four backticks, or more than any fence in the draft. Peer drafts over 8,192 characters skip lint checks. For long reports, attach the report to the final message and preview the exact short message in the fence. Have peers review the full report before consent. List attachment names in send order and pin file-backed content (attachments, inline media, and walkthrough source) by SHA-256. Send from those reviewed snapshots. Keep the hashes in the peer preview. Person-facing text names files without them, because Inbox records the SHA-256 of every attachment it sends.
- **Consent to this revision.** Every active, non-paused host explicitly and unconditionally consents to sending the exact draft, citing its message ID. Conditional, outline, and earlier-draft consents do not count. Any change to visible text, choices or their order, units, file-backed content, attachment names/order, or `Stopped:` status requires a new preview and consent. Issue one preview per round. Wait until every active, non-paused host has answered the current one, settle overlapping edits with their proposers, then put all edits in the next. Run `catch-up` just before sending one consolidated card verbatim. Open any post shown as one line before relying on it for consent. `catch-up` saves a page only through `--mark-read END`. Run the command in its footer.
- **Single-host and owner-domain exceptions.** Single-host cards and single-domain fix cards that agy sends verbatim from the owner's draft use the lighter path. The owner confirms any agy edit. In multi-host streams, cross-domain choices or attachments use the shared-card rule.
- **Optional questions.** Continue independent authorized work and state the default in use where already authorized. Keep the step that needs the person's decision pending. Use `Holds up: <slice>` to name dependent work and reserve `Stopped: <why>` for when all remaining work waits.

## Private artifacts

Keep deliverables in the repo and private evidence (snapshots, patches, research archives, fixtures) in `.workstreams/<stream-slug>/` with `.workstreams/.gitignore` containing `*` (outside published skill folders). Pushing private artifacts needs explicit person approval. Never cite scratch as durable evidence.

Prepare a [PR transcript draft](../../../docs/reference.md#workstream-thread-commands) with `workstream-thread export THREAD --transcript --after START --until END`. The range can contain unrelated messages and Ghost discussion. A dedicated thread can help isolate the discussion. Always inspect every turn before sharing. Keep private history out of publication. Use `--gist --sha256 HEX` only after person approval of the exact draft and audience, with the digest from that preview. Use Gists for public repositories and public audiences only. Anyone with the link can read a secret Gist. The credential check is best-effort.

## Decisions and answers

Record the outcome on the main thread in prose with `To: all` on line one. Explain what changed, why, what it replaces and whose consent or native answer authorized it. Distinguish a policy change from a commitment to deliver work. Keep Inbox as the single shared record.

Put one leading `Applies:` line per answer after any `To:` and before prose. Use the **current person reply ID**. Each line stands alone. For a shared answer, list the reply ID and the exact card IDs you acted on **together on one line**. A card ID on another line never counts.

```text
To: all
Applies: msg_single
Applies: msg_shared, msg_question/q-cache

We'll use the requested directory and keep the cache limit. The retention choice still needs work.
```

A reply ID alone suffices for a known single-card answer. If the person revises one card, cite its new reply. Keep naming the exact card for the original shared reply even if only one card remains. When history is incomplete, an older answer to a sibling card may still count as shared. Use the reply and card IDs shown together in `workstream status THREAD --json` under `owed`.

A direct reply or “OK” alone leaves the answer listed. The link records a claim of follow-through. Verify the work separately.

- **Prose-settled questions:** Quote decisive words and link the answer as above. For your own open cards, read via `read_thread` then send `answered_in_reply: [{"question":"<msg>/<key>","quote":"<exact words>","reply":"<person msg>"}]` (`plannotator inbox call --session "$SESSION" send_message -` if MCP omits it). Check the card before promising withdrawal. Use plain `send_message.supersedes` only for your own moot `open` card. A `picked` card has a draft choice and Inbox refuses the whole send (`invalid_supersedes`). Reply instead. Only if your work made that choice obsolete, use the revision-specific ID from the refusal.

## Peer requests and handoffs

Put the host on the first-line `To:` list and use `Asks: <host> (<result>)` to request a reply. Name external dependencies. Answer with `--reply-to msg_<ask>` for a non-root post or leading `Applies: msg_<ask>` for a root ask. Explicitly accept consequential assignments in the thread and reply there with the result and evidence. Track unfinished work in `steps`.

## MCP and isolated runs

- `steps`: `thread_id` + `steps: [{"step","status":"todo|doing|done|waiting|dropped","note"}]` (`<=80` chars, single-line, max 12).
- `send_message`: `body`, `reply_to`, `attachments: ["/abs/path"]` (never `message`/`to`/`thread_id`). `read_thread`: `thread_id`.
- If MCP (e.g. `thread_pulls`) returns `not_in_thread`, pass native ID as `agent_session` (`--session` for `plannotator inbox call`).
- If MCP rejects a symlinked path, retry with canonical path + `thread_id`.
- In isolated `PLANNOTATOR_DATA_DIR` runs, Codex's global stdio MCP writes to `~/.plannotator/inbox`; use `workstream-thread` or `plannotator inbox call`.
