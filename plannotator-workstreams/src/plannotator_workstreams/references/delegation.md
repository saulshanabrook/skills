# Delegation and Child Orchestration

*Read before dispatching or integrating a child.*

The [authority rules](../../../SKILL.md#authority) apply at every host. Give each child its role, bounded question, acceptance evidence, allowed writes (or read-only scope), and the child limits from `SKILL.md`. Supply minimum primary material in a fresh context for independent work. Use one builder for coupled edits; add children for disjoint writes or independent checks. Apply [model-routing.md](model-routing.md): Codex fresh briefs use `fork_turns="none"` with `model` and `reasoning_effort`; Claude sets explicit `model` alias and `effort`; Antigravity sets child `tier` (no per-call effort).

| Role | Coordinator supplies and verifies |
| --- | --- |
| Design child | Need, dimensions, primary evidence (read-only/scratch probes). Freeze piece before peer exposure. |
| Builder | Agreed behavior, isolated write set, acceptance checks. Return changed paths, checks, open choices. |
| Candidate reviewer | Pinned candidate, criteria, primary inputs, commands. Freeze report before reading builder/peer results. |
| Process auditor | Audit question, interval, read-only Inbox/native commands. Freeze before reading prior conclusions. See [stream reviews](review.md#stream-reviews). |

## Dispatch and return

Post one unindented canonical `Delegation:` line per child (including re-reviews and audits) in the topic-linked Inbox post:

```text
Delegation: leaf=Deep model=<alias-or-id> effort=high child=<exact-native-ID>; reason=Check concurrent writes.
```

- For Antigravity, use `tier=<setting>` instead of `model`/`effort`.
- `leaf=` must be `Mechanical`, `Bounded`, `Deep`, or `Frontier`.
- **`child=` MUST be the exact native child ID** (no slashes or nicknames) so `workstream-thread audit` joins it. If dispatch returns only a symbolic path or nickname, report the dispatch in prose first and emit one canonical `Delegation:` line once the native ID is known.
- When Claude Code withholds a child ID, use `child=host-redacted` with explicit `leaf=`, `model=`, `effort=` and `reason=`. Audit reports the declaration without a native join and lists observed child settings separately. Leave missing native settings unverified and keep withheld IDs out of Inbox posts.
- For Claude Code scratch cleanup, use explicit literal paths or Python's `pathlib`/`shutil`. Passing a shell variable plus a glob to `rm` can leave a background child waiting for an interactive safety prompt even in bypass mode.
- `workstream-thread post`/`piece` auto-stamp a missing `route-table` pin. `post` rejects malformed lines unless `--force` is set. `piece` warns.
- Use `Delegation skipped: <assignment, prior independent evidence or limit, work outstanding>` only for equivalent prior evidence on the same candidate or a real capacity/permission limit. A coordinator's own probe cannot fill a required independent role.
- Stay open to collect running children; avoid unrelated peer wakes while waiting on a child.
- At integration, state input pin, findings, disposition, and `workstream-thread usage`. Routing shortfalls require declaration before witnessed native start.

## Preserve the child's evidence

Freeze raw, unedited child returns before summarizing or replying. For substantive design, review, audit, or disagreement returns, save to [private stream storage](thread.md#private-artifacts) (or cite native session + event range) and cite path + SHA-256 digest in the topic-linked post. Withhold fenced citations until release; freeze all independent first reports before cross-exposure.

## Check a builder return

Verify against agreed acceptance checks. Request one specific correction for missing artifacts/checks before integrating; on an unresolved verified failure, follow [escalation](model-routing.md#route-a-task).

## Disagreement

Reject material findings only with checkable evidence. For unresolved intra-host disagreement, assign the disputed question to a fresh child. For cross-host material disagreement after first reports are fixed, coordinators relay the exact disputed claim, frozen raw returns, and bounded question to read-only children, returning cited evidence through coordinators while keeping original findings intact.

## Gated orchestration authorization

Single children use normal host delegation. For gated multi-agent orchestration (Swarm, Workflow), the grant in a Claude session's current launch prompt is sufficient, including on resume. Without a grant for the current launch, including when joining manually, run `workstream config get orchestration` (global setting, no `--project`; see `--help`). Only the person sets `allow`. On `ask`, route one `:::question` through `agy` and continue unblocked work. Even `allow` respects native approval and capacity limits.
