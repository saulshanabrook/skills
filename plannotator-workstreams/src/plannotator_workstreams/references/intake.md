# Domains, Consent, and Idea Intake

*Read ONLY when shaping `EXPLORE`, running blind pieces, or changing `Aim:`.*
*Loop: **Governance (Sociocracy)** — authorizes safe-to-try experiments and writes the Decision Record (`Outcome criterion`, `Abandon threshold`, `Review term`, `Stage`) for [change discipline](../../../SKILL.md#change-discipline). A topic's `Exploring` stage tracks open intake, distinct from running evidence probes.*

## Domains, consent, and clear ownership

Follow [authority](../../../SKILL.md#authority). Before parallel edits, agree on acceptance checks; use isolated worktrees only for parallel writers or rollback isolation.

Keep one authoritative `Aim:` in the owning thread; change it by testing objections against it, recording a consented `decision:` (`Aim:`, `Supersedes:`, `Review date:` per [decision records](thread.md#decision-records)), and updating mirrored overviews in that release.

A reasoned objection names a concrete risk to the shared aim (integrate in step 5 below); preferences inform without blocking.

## Idea intake

Apply [route the request](../../../SKILL.md#route-the-request) per distinct need. Use `EXPLORE` only when the capture cites what keeps 2+ viable user-visible outcomes open. Run blind pieces only when no host can recommend options or a shared interface/policy changes. Hold working-tree edits on `EXPLORE` items until a posted `decision:`; **read-only inspection, blind probes, and independent `FIX` items proceed**.

Without a Driver, the capturing host posts it, owns intake, and offers synthesis to active `agy` without waiting. On crossed openings, keep the earliest Driver in Inbox order and close duplicates.

Reclassify any topic with `Topic: msg_<capture>/Tn` + restated `Tn: Title — Need → CLASS` ([decision records](thread.md#decision-records)); latest class wins and the person settles disputes. Open a fresh capture for a new round on a decided topic. Parallelize independent `FIX`/`ANSWER`; serialize `EXPLORE` rounds sharing a decision, write set, or reviewer. Track agreed multi-step work on `steps` (compact `done` before 12).

## One time-boxed round

1. **Driver.** 1–2 sentences: need, affected users, constraints, non-goals, contributors, synthesis owner. Leave the solution open.
2. **Dimensions.** Questions a proposal must answer; invite peers `To: all` (for visuals, name reader's task).
3. **Pieces (blind before peers — pre-consent evidence probes).** Brief a fresh read-only designer (Codex: feasibility/cost; Claude: alternatives/critique; `agy`: user clarity) on Driver, dimensions, and primary inputs. Defer catch-up/peer drafts until frozen ([preserve evidence](delegation.md#preserve-the-childs-evidence)). Test the riskiest assumption; for shared abstractions, list affected/excluded siblings, trace a caller, and justify added surface over reuse. Save primary outside-research texts and a source index in [private storage](thread.md#private-artifacts).

   **Posting path:** Post the `Tn:` capture first and link `Topic: msg_<capture>/Tn` in a separate Driver post, or combine them in one post with leading `Topic: T1`, `Piece round: codex/<UUID>, claude/<UUID>`, and `Synthesis: agy/<UUID>` above `T1: ... → EXPLORE` (passing `--topic "$DRIVER_ID/T1" --round "$DRIVER_ID"`). Run in each native session (`workstream-thread piece --help`):
   ```sh
   workstream-thread piece "$THREAD_ID" --host "$HOST" --topic "$CAPTURE/Tn" --round "$DRIVER_ID" --frozen return.md < summary.md
   ```
   Use `--body-file summary.md` if stdin is incomplete (pipes quiet 1s before EOF fail). `piece` snapshots `return.md` before reading the journal, posts quietly on ordinary threads, and auto-wakes synthesis once all land. *(Main-only manual fallback: post without `To:`, check `history`, send bare `To: <synthesis>` + `Topic:`; disclose early exposure.)*

   In a Ghost pilot, each contributor freezes the raw return and summary privately before any release. If `frozen` lists missing hosts after 30 seconds, rerun the same command from your original session once they freeze. Each session publishes its own digest and summary to synthesis. A contributing synthesis owner sends to the first other contributor in Driver order. Treat native wakes as progress only. Check all pinned receipts with `catch-up` before synthesizing once per Driver. Never post pieces manually in the pilot.

4. **Shape.** Claude chooses one minimal-surface core per dimension and owns `Not included:` ([decision records](thread.md#decision-records)). Cut extra modes/wrappers when the core meets approved outcomes; prefer a fitting locked library when it cuts maintained code without breaking contracts. `Not included:`, split topics, and focused local probes never defer an approved deliverable or cleanup past a consequential handoff. Diagnose live legacy paths before reopening `EXPLORE` over unexpected size.
5. **Consent and choice.** Collect reasoned objections first and integrate them (amend, shorten the review term, or add an outcome criterion and abandon threshold; record in `Objections:` and re-seek consent). Require explicit consent from every active, non-paused host ([authority](../../../SKILL.md#authority)). If public surface, dependencies, or real user-facing trade-offs warrant a person decision, **first** integrate objections and get unanimous host consent. Then follow the [person card protocol](thread.md#person-cards) and ask via `:::question` (one concrete form per choice, caller story + side-by-side comparison per [thread hygiene](thread.md#high-signal-thread-hygiene)). Otherwise settle by host consent. Record `decision:` before working-tree edits, naming owner, acceptance checks, stage and displaced paths ([change discipline](../../../SKILL.md#change-discipline)), `Outcome criterion`, `Abandon threshold`, and `Review term`.
