# Domains, Consent, and Idea Intake

*Read ONLY when shaping an `EXPLORE` topic, running a blind piece round, or changing `Aim:`.*

## Domains, consent, and clear ownership

Follow [authority](../../../SKILL.md#authority) for roles, commits, publication, and consent. Before parallel edits, agree on disjoint write sets and acceptance checks; use isolated git worktrees only for parallel writers or rollback isolation.

Keep one authoritative `Aim:` in the project's owning thread. To change it, test objections against the current aim, record a consented `decision:` with `Aim:`, `Supersedes:`, and `Review date:`, and update mirrored overviews in that release.

A reasoned objection identifies a concrete risk to the shared aim. Collect objections first; resolve by amending the proposal, shortening the review term, or adding an outcome criterion and abandon threshold. Record resolutions in `Objections:` and re-seek consent. Preferences inform design without blocking it.

## Idea intake

Apply [route the request](../../../SKILL.md#route-the-request) per distinct need. Use `EXPLORE` only when the capture line names two viable user-visible outcomes and cites the source keeping each open. Run blind pieces only when no host can name/recommend the options, or the choice changes a shared interface or policy. Hold edits on `EXPLORE` items until a posted `decision:`; read-only inspection and independent `FIX` items proceed.

If no Driver is visible on the topic, the capturing host posts the Driver, acts as intake owner, and offers synthesis to active `agy` without waiting. If openings cross, keep the earliest Driver in Inbox order and close duplicates.

Reclassify any topic with `Topic: msg_<capture>/Tn` + restated `Tn: Title — Need → CLASS` (latest class wins; person settles it). Attach working posts and design/policy/work-shaping `:::question` cards to their topic (`Topic: msg_<capture>/Tn`, same-message single `Tn:`, or `Topic:` first in mixed-topic card context). Operational `:::action` and unlinked one-off `:::question` cards stay in Inbox only. Open a fresh capture for a new round on a decided topic (`Resolves:` + `Supersedes:` on replacement). Independent `FIX`/`ANSWER` items run in parallel; serialize `EXPLORE` rounds sharing a decision, write set, or reviewer. Offer queued work with `Offers:`; keep agreed multi-step work on `steps` (compact `done` before 12).

## One time-boxed round

1. **Driver.** One or two sentences: need, who is affected, constraints, non-goals, expected contributors, synthesis owner. Leave the solution open.
2. **Dimensions.** Name the questions a proposal must answer; invite peers together `To: all` (for visuals, name the reader's task).
3. **Pieces (blind before peers).** Each contributor briefs a fresh read-only designer (Codex: feasibility/cost; Claude: alternatives/critique; `agy`: user clarity) on Driver, dimensions, and primary inputs. Defer thread catch-up and peer drafts until frozen. Freeze the return unchanged ([preserve evidence](delegation.md#preserve-the-childs-evidence)). Test the riskiest assumption; for shared abstractions, list affected/excluded siblings, trace an existing caller, and justify added surface over a smaller reuse. Save primary outside-research texts in [private storage](thread.md#private-artifacts) with a source index.

   **Posting path (preferred):** Include `Topic: msg_<capture>/Tn`, `Piece round: codex/<UUID>, claude/<UUID>`, and `Synthesis: agy/<UUID>` in the Driver header. Each contributor runs in its native session:
   ```sh
   workstream-thread piece "$THREAD_ID" --host "$HOST" --topic "$CAPTURE/Tn" --round "$DRIVER_ID" --frozen return.md < summary.md
   ```
   Use `--body-file summary.md` when the host does not provide a complete stdin stream. An input pipe that goes quiet for one second before EOF is rejected. It snapshots `return.md` before reading the journal, posts quietly, and auto-wakes the synthesis owner once all pieces arrive. *(Manual fallback: post without `To:`, check `workstream-thread history`, then send a bare `To: <synthesis owner>` + `Topic:` wake once all pieces exist; disclose any early exposure.)*

4. **Proposal shaping and consent.** Claude (Proposal Drafter) chooses one minimal-surface core per dimension and owns `Not included:` (rejected alternatives or out-of-scope cuts + reasons, or `none` when none were cut). Cut extra modes/wrappers when the chosen design meets the approved outcome; prefer a fitting locked library when it cuts maintained code without breaking contracts. Under [change discipline](../../../SKILL.md#change-discipline), `Not included:`, split topics, and focused local probes never defer an approved deliverable or cleanup past a consequential handoff (keep local slices `Partial:` / `Reach: local` while larger approved work remains). Ask the person via `:::question` (one concrete form per choice) only when public surface, dependencies, or real user-facing trade-offs warrant it, **after** unanimous agent consent and integrated objections. For non-obvious API or design trade-offs, include the caller story and side-by-side comparison ([thread.md](thread.md#high-signal-thread-hygiene)). Name owner, acceptance checks, and review term. For replacements, name the stage using [change discipline](../../../SKILL.md#change-discipline). List the live paths to delete in the acceptance checks, or record the explicitly approved production transition with its consumer and removal condition. Diagnose legacy paths still in use before reopening `EXPLORE` over unexpected size. Record `decision:` before working-tree edits ([decision records](thread.md#decision-records)).
