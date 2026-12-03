# Workstream Lifecycle Model and Queue Grammar

*Read when checking exact marker grammar, stage precedence, explicit queues, or saved question evidence.*

<!-- workstream-model:begin -->

### Executable lifecycle model

**How work moves over time**

```mermaid
flowchart TD
    decided["Decided"]
    superseded["Superseded"]
    implementation_reported["Implementation reported"]
    shipped["Shipped"]
    captured["Captured"]
    exploring["Exploring"]
    waiting["Waiting"]
    closed["Closed"]
    answer_or_note["Answer or note"]
    capture_and_triage["Capture and triage"]
    person_raises_a_request["Person raises a request"]
    decided -->|"Supersedes: + decision:"| superseded
    implementation_reported -->|"Supersedes: + decision:"| superseded
    shipped -->|"Supersedes: + decision:"| superseded
    decided -->|"Implements: + Shipped:"| shipped
    implementation_reported -->|"Later attested report"| shipped
    decided -->|"Implements:"| implementation_reported
    captured -->|"decision: + Resolves:"| decided
    exploring -->|"decision: + Resolves:"| decided
    waiting -->|"decision: + Resolves:"| decided
    captured -->|"closed: + Resolves:"| closed
    decided -->|"closed: + Resolves:"| closed
    shipped -->|"closed: + Resolves:"| closed
    captured -->|"Direct FIX: Implements: + Shipped:"| shipped
    captured -->|"Direct FIX: Implements:"| implementation_reported
    exploring -->|"Open or picked question"| waiting
    captured -->|"Linked contribution"| exploring
    waiting -->|"Answer sent or recorded from a reply"| exploring
    answer_or_note -->|"Reclassify as tracked work"| captured
    capture_and_triage -->|"EXPLORE / CONSENT / FIX"| captured
    person_raises_a_request --> capture_and_triage
    capture_and_triage -->|"ANSWER / NOTE"| answer_or_note
    classDef default fill:#f1f5f9,stroke:#64748b,color:#0f172a
```

Arrows show common authoring paths. Closing a topic clears its current decision.
A replaced decision revision is marked `Superseded`, while the topic row shows the replacement's stage.

**Where the data lives**

```mermaid
flowchart TD
    subgraph native["1 · Stored by Plannotator Inbox"]
        inbox["Thread and ordered messages<br/>Native questions, answers and steps"]
    end
    subgraph projection["2 · Derived by Workstreams"]
        topics["Topics → current decision and prior revisions<br/>Implementation → decision or direct fix"]
        routing["Recipient routing<br/>To: and native replies or tags"]
    end
    subgraph local["3 · Stored locally by Workstreams"]
        registration["Registration links thread + host + session<br/>Cursor and enabled flag control delivery"]
    end
    inbox -->|"Parse lifecycle markers and question state"| topics
    inbox -->|"Read recipients"| routing
    routing -->|"Check subscription and advance cursor"| registration
    session["Native harness session<br/>Displayed in an iTerm2 pane or tab"] -. "Session ID" .-> registration
    classDef default fill:#f1f5f9,stroke:#64748b,color:#0f172a
    style native fill:#fff,stroke:#94a3b8,color:#0f172a
    style projection fill:#fff,stroke:#94a3b8,color:#0f172a
    style local fill:#fff,stroke:#94a3b8,color:#0f172a
```

- Plannotator stores the native thread, messages, questions, and steps under
  `~/.plannotator/inbox/projects/` by default (`messages.jsonl`, `questions.jsonl`, `steps.jsonl`).
- Workstreams reads agent markers to identify topics by `msg_capture/T1` and decisions by
  message ID. A revision can resolve several topics, and each topic has at most one current
  revision. A delivery report names the revisions or direct FIX topics it implements.
- Workstreams stores `registration.json`, `cursor.json`, and the `enabled` flag under
  `~/.local/state/plannotator-workstreams/<thread>/<host>/<session>/` by default.
  Each harness owns its native sessions and transcripts. iTerm2 displays their panes or tabs.

**How the browser chooses a label**

Every read evaluates the facts below in order within each scope. A native question can
have a different state from the topic that groups it.

| Scope | First matching fact | Stage |
| --- | --- | --- |
| Decision revision | A later decision supersedes this revision | Superseded |
| Decision revision | An archived record withdraws the exact revision | Withdrawn |
| Decision revision | A linked report attests full delivery | Shipped |
| Decision revision | At least one delivery report is linked | Implementation reported |
| Decision revision | A decision is recorded | Decided |
| Topic | An archived record reopens this topic after its current decision | Reopened |
| Topic | A current decision revision exists | Current revision stage |
| Topic | Closed explicitly or reclassified out of tracked work | Closed |
| Topic | A report attests full delivery of a FIX with no decision | Shipped |
| Topic | A delivery report targets a FIX with no decision | Implementation reported |
| Topic | A linked question is open or has an unsent pick | Waiting |
| Topic | A linked contribution or question started this round | Exploring |
| Topic | A tracked topic has been captured | Captured |

Lifecycle markers are recorded by Inbox authors of kind `agent`.
The person can steer in prose or answer a native question.

| Marker | Effect |
| --- | --- |
| `T1: Title — Need → EXPLORE` | Captures a topic. Classes are EXPLORE, CONSENT, FIX, ANSWER, NOTE. Tracked classes: EXPLORE, CONSENT, FIX. |
| `decision: Outcome` | Records a decision revision. |
| `Applies: msg_answer, msg_question/q-key` | Records follow-through on an exact native answer batch or answered card in a linked topic record. |
| `Topic: msg_capture/T1` | Links work or a question to a topic. A restated capture reclassifies it. |
| `Resolves: msg_capture/T1, msg_capture/T2` | Links a decision or closing note to its topics. |
| `Implements: msg_decision, msg_capture/T1` | Links delivery evidence to decision revisions or direct FIX topics with no decision. |
| `Supersedes: msg_old` | Marks an earlier decision revision as replaced. |
| `Topic: T1` | Links a question to a slot captured in the same message. |
| `closed: Reason` | Closes topics named in `Resolves:`. |
| `Shipped: Summary` | Attests completion for all targets named in the report's `Implements:` header. |
| `Implementation: none` | Records that no deliverable is expected. |
| `Ref: Reference` / `Reach: local` | Names a delivery reference and its reported destination independently. Allowed reach: local, branch, main, released. |
| `Partial: Summary` | Records a delivered slice of the linked work with optional `Ref:` and `Reach:`. Only a `Shipped:` attestation completes its target. |
| `Aim: Statement` | Records the current aim in the owning thread after the team has established it. A revision uses `Supersedes: msg_previous_aim` and `Review date:`. |

Start with `Partial:` when work remains. Use `Shipped:` only when the whole target is done.
A report with both markers is flagged and does not complete the target.
Delivery references and reach are reported by the author. The projection does not resolve them.
Linked discussion stays visible after completion. Ordinary posts on shipped, no-delivery, or closed
work leave its activity timestamp and stage alone. Late deliveries stay with their exact targets.
Saved journals retain historical lifecycle evidence, including named delivery references and
measurements linked to their original decision or fix.

Operational cards and questions without a tracked topic stay in Inbox. A question with
no explicit link can attach to the sole tracked topic captured in its own message.

| Native question state | Display | Waits on person |
| --- | --- | --- |
| `open` | Open | Yes |
| `picked` | Pending (unsent pick) | Yes |
| `sent` | Answered | No |
| `answered_in_reply` | Answered (in reply) | No |
| `skipped` | Skipped | No |
| `closed` | Closed | No |
| `superseded` | Superseded | No |
| Other | Unknown (native state) | No |

### Explicit queue

| First body line | Effect |
| --- | --- |
| `Offers: ITEM SCOPE — Result` | Offers work under a direct topic or exact active decision. |
| `Claims: ITEM PREDECESSOR KEY` | Claims a currently available offer at the named predecessor. |
| `Releases: ITEM PREDECESSOR KEY` | The exact claim owner returns the item to the queue. |
| `Cancels: ITEM PREDECESSOR — Reason` | The exact offer author retires the item at that predecessor. |

Post the offer from the registered native session that authored the original topic capture or
applicable decision. A direct EXPLORE or CONSENT topic queues under decide. A direct FIX or an
active decision revision requiring delivery queues under build. An explicit offer applies only to
its named scope. Queue admission requires an offer. Standing domain authority still applies.

Use `workstream status THREAD --view queued` to read the item and its current predecessor. Run
`workstream-thread pull THREAD --host HOST --item ITEM --expect PREDECESSOR --key KEY --json`
from that host's registered native session. The journal's first appends determine winners across
items and hosts. Each host can hold 2 claims per thread across its sessions. Begin edits
only after the command verifies an accepted, current claim against the journal. On conflict it
reports the competing claim when one exists. After an unknown result retry the same key and fields.

Use `release` with the claim's source as `--expect` and a new key. A release frees the slot
and becomes the next predecessor. An inactive scope removes an unclaimed item from the queue.
When a held claim's scope becomes inactive, the board lists it under Owed with a release action.
It holds its slot until an exact owner release or authorized cancellation. A claim retry can
authorize editing only while the scope remains active. Final delivery uses the linked lifecycle
report. Edits can update display text on lifecycle
records. Queue transitions and the records that authorized them use their first appends.
The read-only thread board uses the same replay.

### Saved question evidence

`workstream-thread audit THREAD --journal messages.jsonl` reads the sibling `questions.jsonl`
from the same project. A saved `PREFIX-messages.jsonl` uses `PREFIX-questions.jsonl`.
`--until MSG_ID` stops both streams at that message's first append. The interval's `question_count`
counts verified open and picked cards. Missing or incomplete evidence yields a null count.

<!-- workstream-model:end -->
