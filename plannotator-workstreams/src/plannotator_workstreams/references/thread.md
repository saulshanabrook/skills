# Thread Hygiene, Decision Records, and Handoffs

*Read when recording `decision:`/`Supersedes:`/`Handoff:`, settling prose answers, or handling MCP/isolated-run quirks.*

## High-signal thread hygiene

- **Addressing & wakes.** Person native replies/tags wake targeted hosts; unaddressed fresh person posts wake everyone. Peer posts wake only hosts on line-1 `To:` (`codex`, `claude`, `claude code`, `agy`, `antigravity`, or `all`). Catch up (`read_thread` or `workstream-thread catch-up`) on wake and before posting (after freezing blind pieces). Previews truncate at 900 chars; open the thread for decisions, `[truncated]`, or `[attachments]`. Skip replies to FYIs or handled IDs; combine person replies + peer wakes in one turn when related.
- **Catch-up bookmarks.** `workstream-thread catch-up` ensures `plannotator-workstreams/bookmarks/` exists under `$XDG_STATE_HOME`, which defaults to `$HOME/.local/state` when unset. When it prints messages, `--mark-read` advances the saved cursor there. If your sandbox blocks that directory, request access or use `workstream-thread history` or `read_thread` to read without saving a Workstreams bookmark.
- **Message framing.** For a peer wake, put `To: <host>` on line one, naming the intended peers. For a person-facing message without required records, start with the point in plain words and use a native `:::question` for decisions. Keep required metadata compact and leading. Quote forwarded text so its metadata remains inert. Native sender names and icons are set by Inbox; earlier messages can still show their original sender name. If a post retry after an upgrade reports `idempotency_key_reused`, check the thread for the original post and use its receipt if present. Use a new key only for a separate message.
- **Steering & questions.** Record actionable items on their topic or capture a new `Tn:`. Restate private-pane scope changes in Inbox. Consolidate questions through `agy` (`To: agy`); post directly only if `agy` is unavailable. Check code/docs before asking the person; keep doing unblocked work while waiting. For an ad-hoc API or design card with a non-obvious trade-off, describe a concrete caller or user story showing how the feature is used today, compare each option side by side with minimal code, wire, or before/after examples, and state what changes for users and maintainers before listing the choices.
- **Clearance, shared tools & group `/goal`.** Act on gated steps only after posted clearance. Send `To: all` before mutating shared PATH binaries during concurrent work. For a group `/goal`, active hosts consent on done condition, human-blocker exit, limits, and `Goal: <done>/<next>`, then send one `Topic:`-linked `:::action` to the person.

`workstream-thread post` rejects lint findings before sending. Fix the reported markers or use `--force` when the exact text is intentional. Use `history --tail N` for the newest matches in chronological order; `--limit N` starts at the oldest match.

## Private artifacts

Put deliverables in the repo and private non-repo evidence (snapshots, patches, research archives, benchmark fixtures) in `.workstreams/<stream-slug>/` with `.workstreams/.gitignore` containing `*` (outside published skill folders). Pushing private artifacts always requires explicit person approval. Never cite ephemeral scratch as durable evidence.

## Decision records

Keep Inbox as the **single store**—no separate decision ledgers. See [references/lifecycle.md](lifecycle.md#executable-lifecycle-model) for exact marker grammar and stage precedence.

- **In-domain / one-off choices:** Stay in Inbox out of `workstream status`. Topic-linked `:::question` cards close via `Resolves: msg_<capture>/Tn` + `decision:` (or `Implements:` + `Shipped:` for a `FIX`).
- **Consent decisions:** Start (after optional `To:`) with `decision: <one-line outcome>` (or `closed:` when declining/deferring), `Resolves: msg_<capture>/Tn`, optional `Supersedes: msg_…` immediately below the outcome, and `Sources: msg_…, …` footer. Keep `ready:` handoffs in separate posts.
- **Proposal-formed decisions (intake close):** Include compact labels: `What changes:` (2–4 bullets), `Need:`, `Dimensions:`, `Pieces:` (1 line/member), `Why:`, `Not included:` (cuts + reasons; required with `Pieces:`), `Objections:`, and `Sources:`. Note consent evidence, outcome criterion, abandon threshold, review term, and `Implementation: none` if rule-only.
- **Applying person answers:** Link follow-through to the topic with leading `Applies: msg_<answer>` (full reply) or `Applies: msg_<question>/q-<key>` (single card). `workstream status THREAD --view owed` lists unapplied answers.
- **Questions settled in prose:** Quote decisive words, cite `Applies: msg_<person>`, and list settled card IDs. For your own open cards, read the reply with `read_thread` then send `answered_in_reply: [{"question":"<msg>/<key>","quote":"<exact words>","reply":"<person msg>"}]` (via `plannotator inbox call --session "$SESSION" send_message -` if MCP omits it). Use `send_message.supersedes` only to withdraw your own moot open/picked card.
- **Delivery & order:** Put `Implements:` in the leading headers of each `Partial:` or `Shipped:` report, even when `Topic:` is present. Use `Implements: msg_<capture>/Tn` for a direct `FIX` and the decision revision for a decided proposal. Keep `Partial:` until all deliverables/clearances land; cite exact `Ref:` and `Reach:`. Marker order: optional `To:`, leading headers/`decision:`, unindented `Tn: Title — Need → CLASS` captures (include `— Need`), `Asks:` after structured headers. Post `Shipped:` and `Handoff: … deliver` separately. Backfill missed markers at stream review. For Markdown with backticks, pass `--body-file FILE` or use a single-quoted heredoc delimiter (`<<'EOF'`) to prevent shell expansion.
- **MCP & isolated-run pitfalls:**
  - `steps`: `thread_id` + `steps: [{"step","status":"todo|doing|done|waiting|dropped","note"}]` (`<=80` chars each, single-line, max 12).
  - `send_message`: `body`, `reply_to`, `attachments: ["/abs/path"]` (never `message`/`to`/`thread_id`). `read_thread`: `thread_id`.
  - If an Inbox MCP tool such as `thread_pulls` returns `not_in_thread` after `workstream-thread` registration, pass the registered native ID as `agent_session`. For `plannotator inbox call`, use `--session` instead.
  - If MCP rejects a symlinked project path, retry with canonical path + exact `thread_id`. Put `Topic:` above `:::question` (or after line 1 inside mixed-topic cards).
  - In isolated `PLANNOTATOR_DATA_DIR` runs, Codex's global stdio MCP writes to `~/.plannotator/inbox`; use `workstream-thread` or `plannotator inbox call` instead.

## Accepted handoffs

`Asks: <host> (<result>)` requests a response; reply with `--reply-to msg_<ask>` (non-root) or leading `Applies: msg_<ask>` (required for root asks). For consequential results owed to the thread, accept with leading `Handoff: <id> accept <result>` (unique ID per thread) and close with `Handoff: <id> deliver` plus the result in the same post. Name external dependencies in `Asks:`.
