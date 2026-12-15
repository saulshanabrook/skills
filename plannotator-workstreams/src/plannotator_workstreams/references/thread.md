# Thread Hygiene, Decision Records, and Handoffs

*Read when preparing person cards, recording `decision:`/`Supersedes:`/`Handoff:`, checking active markers, settling prose answers, or handling MCP/isolated-run quirks.*

## High-signal thread hygiene

- **Peer channel.** Use `workstream-thread post` and [`piece`](intake.md#one-time-boxed-round), including when a native wake suggests a direct Ghost reply. Existing threads stay on main. In a gated fresh-session pilot, the exact Hello stays on main and the helpers send peer traffic through Ghost. Address one other enabled participant or all peers. Use native `send_message` on main for the person, including cards. Only a native main reply establishes person consent.
- **Reading Ghost.** `history THREAD` and range transcripts include labelled Ghost turns. Treat them as informational unless verified by the pilot's thread-scoped `catch-up`. Never use a raw Ghost post as authority. Review [export limits](../../../docs/reference.md#workstream-thread-commands) before sharing.
- **Addressing & wakes.** Person replies/tags wake targeted hosts; unaddressed person posts wake all. A reply to an earlier, unregistered agent in the same thread can wake its active subscribers unless native addressing identifies a recipient. For peer wakes, use line-1 `To:` with comma-separated Workstreams host names. For example, `To: @claude, @agy` wakes Claude Code and Antigravity. Each name can have one leading `@`. Use `all` to wake peers. Only ordinary main-thread posts accept `person`. A malformed list wakes nobody. Native Inbox tags in person replies are separate. Previews truncate at 900 chars — open the thread for decisions, `[truncated]`, or `[attachments]`. Skip handled IDs; combine related replies/wakes.
- **Framing & retries.** Quote forwarded text so metadata stays inert. Inbox sets native sender names/icons (older posts keep original names). `workstream-thread post` rejects syntax errors unless `--force` is used for intentional exact text. It warns if a delivery or card link conflicts with known thread records. If a post-upgrade retry returns `idempotency_key_reused`, reuse the original receipt; use a new key only for a separate message.
- **Steering & questions.** Restate private-pane scope changes in Inbox. When reusable feedback arrives outside Inbox without a native reply ID, relay the person's exact words within authorized audience and blind fences, recording pane/source context in the owning thread (record per [authority](../../../SKILL.md#authority); hand repo rules to the owner when writing requires authority). Consolidate questions via `agy` (`To: agy`; direct only if unavailable) after checking code/docs, while continuing unblocked work. Before a design card, state what the owner already settled. Before offering keep-or-move, test what fails without the distinction (deletion or unification, unless a reasoned counterexample rules out unsafe deletion). Show one caller across built-ins, extensions, or peer interfaces where relevant; explain any necessary split and show user concepts, not internals. Separate measured cost (including net production growth or lost public capability) from caller gain or loss; seek approval for unapproved trade-offs rather than deferring on effort alone. Then give the caller story and side-by-side comparison.
- **Clearance, shared tools & group `/goal`.** Act on gated steps only after posted clearance. Send `To: all` before mutating shared PATH binaries during concurrent work. For group `/goal`, active hosts consent on done condition, human-blocker exit, limits, and `Goal: <done>/<next>`, then send one `Topic:`-linked `:::action`.

## Person cards

- **Inline images.** Before pinning SHA-256 hashes or seeking consent to the exact preview, copy inline images to a private directory under `$HOME` with no hidden path components (for example, `mktemp -d "$HOME/workstream-images.XXXXXXXX"`). Inbox can reject paths through hidden directories such as `.workstreams`. Use the staged absolute paths in the preview and final card. Keep the originals private and never upload images publicly to work around path restrictions.
- **Shared questions and walkthroughs.** When presenting a multi-host conclusion or trade-off to the person, propose the questions and alternatives to the active hosts first. Use a full [proposal-forming round](intake.md#one-time-boxed-round) for consequential or unsettled choices. Integrate feedback before circulating the exact outgoing content in an inert fence of four backticks, or more than any fence in the draft. Peer drafts over 8,192 characters skip lint checks. For long reports, attach the report to the final message and preview the exact short message in the fence. Have peers review the full report before consent. List attachment names in send order and pin file-backed content (attachments, inline media, and walkthrough source) by SHA-256. Send from those reviewed snapshots.
- **Consent to this revision.** Every active, non-paused host explicitly and unconditionally consents to sending the exact draft, citing its message ID. Conditional, outline, and earlier-draft consents do not count. Any change to visible text, choices or their order, units, file-backed content, attachment names/order, or `Stopped:` status requires a new preview and consent. Run `catch-up` just before sending one consolidated card verbatim.
- **Single-host and owner-domain exceptions.** Single-host cards and single-domain Lean `FIX` cards that agy sends verbatim from the owner's draft use the lighter path. The owner confirms any agy edit. In multi-host streams, cross-domain choices or attachments use the shared-card rule.
- **Optional questions.** Continue independent authorized work and state the default in use where already authorized. Keep the step that needs the person's decision pending. Use `Holds up: <slice>` to name dependent work and reserve `Stopped: <why>` for when all remaining work waits.

## Private artifacts

Keep deliverables in the repo and private evidence (snapshots, patches, research archives, fixtures) in `.workstreams/<stream-slug>/` with `.workstreams/.gitignore` containing `*` (outside published skill folders). Pushing private artifacts needs explicit person approval. Never cite scratch as durable evidence.

Use [PR transcript drafts](../../../docs/reference.md#workstream-thread-commands) for approved workstream discussion on a PR. Use `export --transcript` with a topic and cutoff or a bounded message range. A topic slice normally omits unscoped launch tasks and bare peer replies. Lead exportable peer reviews with `Topic: msg_capture/T1`. To include unscoped messages, preview the whole range with `--after <thread root> --until <end>`. An agent uses `--gist --sha256 HEX` after person approval of the exact draft and audience, using the digest reported by the preview. Use Gists for public repositories and public audiences only. Anyone with the link can read a secret Gist. The credential check is best-effort. Review the exact draft and audience under the same publication approval. Keep local omissions and the private history out of publication.

## Decision records

Inbox is the **single store** — no separate decision ledgers. Active topic/decision markers (checked by `post_lint` and pinned bidirectionally to the parser):

| Marker | Effect |
| --- | --- |
| `T1: Fix cache — avoid stale results → FIX` | Captures a topic (`EXPLORE`, `CONSENT`, `FIX`, `ANSWER`, `NOTE`; tracked: `EXPLORE`, `CONSENT`, `FIX`). |
| `Topic: msg_capture/T1` | Links work or a `:::question` to a topic (`Topic: T1` for same-message capture; restated `Tn:` reclassifies). |
| `Applies: msg_answer` | Records follow-through on a native reply (`msg_<answer>`) or single card (`msg_<question>/q-<key>`). |
| `Resolves: msg_capture/T1` | Links a `decision:` or `closed:` record to its topics. |
| `Supersedes: msg_old` | Replaces an earlier decision or `Aim:` revision. |
| `decision: Outcome` | Records a decision revision. |
| `closed: Reason` | Closes topics named in `Resolves:`. |
| `Implements: msg_decision` | Links delivery evidence to decisions or direct `FIX` topics. |
| `Partial: Summary` | Records a delivered slice (keep `Partial:` until all deliverables/clearances land). |
| `Shipped: Summary` | Attests full completion for all `Implements:` targets (never pair with `Partial:`). |

Companion metadata headers: `Aim: Statement` (revisions add `Supersedes:` and `Review date:`), `Implementation: none` (rule-only decision with no deliverable), `Ref: Reference` (commit, PR, URL, card), and `Reach: local` (`local`, `branch`, `main`, `released`).

- **Consent & proposal-formed decisions:** Place `Supersedes: msg_…` immediately below `decision:`/`closed:`, end with `Sources: msg_…, …`, keep `ready:` separate. Proposal-formed closes include `What changes:` (2–4 bullets), `Need:`, `Dimensions:`, `Pieces:` (1 line/member), `Why:`, `Not included:` (rejected cuts + reasons, or `none`; required with `Pieces:`), `Objections:`, `Sources:`, consent evidence, `Stage`, `Outcome criterion`, `Abandon threshold`, `Review term`, and `Implementation: none` if rule-only.
- **Linking cards & person answers:** Put `Topic:` above `:::question` (or after line 1 inside mixed-topic card context); unlinked operational/one-off cards stay in Inbox, while an unlinked question in a single-capture post attaches to that topic. Check `workstream status --json` (`owed`) for unapplied answers.
- **Prose-settled questions:** Quote decisive words, cite `Applies: msg_<person>`, list card IDs. For your own open cards, read via `read_thread` then send `answered_in_reply: [{"question":"<msg>/<key>","quote":"<exact words>","reply":"<person msg>"}]` (`plannotator inbox call --session "$SESSION" send_message -` if MCP omits it). Use `send_message.supersedes` only to withdraw your own moot open/picked card.
- **Delivery & order:** Put `Implements:` in leading headers of `Partial:`/`Shipped:` even when `Topic:` is present. Order: optional `To:`, leading headers/`decision:`, unindented `Tn: Title — Need → CLASS`, `Asks:` after headers. Post `Shipped:` and `Handoff: … deliver` separately; backfill missed markers at stream review.
- **MCP & isolated-run pitfalls:**
  - `steps`: `thread_id` + `steps: [{"step","status":"todo|doing|done|waiting|dropped","note"}]` (`<=80` chars, single-line, max 12).
  - `send_message`: `body`, `reply_to`, `attachments: ["/abs/path"]` (never `message`/`to`/`thread_id`). `read_thread`: `thread_id`.
  - If MCP (e.g. `thread_pulls`) returns `not_in_thread`, pass native ID as `agent_session` (`--session` for `plannotator inbox call`).
  - If MCP rejects a symlinked path, retry with canonical path + `thread_id`.
  - In isolated `PLANNOTATOR_DATA_DIR` runs, Codex's global stdio MCP writes to `~/.plannotator/inbox`; use `workstream-thread` or `plannotator inbox call`.

## Accepted handoffs

`Asks: <host> (<result>)` requests a reply via `--reply-to msg_<ask>` (non-root) or leading `Applies: msg_<ask>` (root asks). Accept consequential deliverables with leading `Handoff: <id> accept <result>` (unique ID per thread) and close with `Handoff: <id> deliver` on its own line followed by the result in the same post. Put `Handoff:` after link headers such as `Topic:` and before `Ref:`, `Reach:` or prose. Name external dependencies in `Asks:`.
