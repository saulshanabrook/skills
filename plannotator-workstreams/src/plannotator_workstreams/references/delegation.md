# Delegation and Child Orchestration

*Read before dispatching or integrating a child.*

[Authority rules](../../../SKILL.md#authority) apply at every host. Within approved work, Codex assigns substantial coupled implementation or debugging to one fresh builder child with exclusive write access to the assigned paths. Codex makes this assignment without asking the person for separate approval. Delegation is barred if a person or host instruction prohibits it or a capacity limit prevents it. The root stays read-only there until the builder returns. Nontrivial fixes still require independent review. The root cannot review its own work independently. Add children only for disjoint writes or independent checks.

Transferring context costs time. Give each child its role, bounded question, minimum primary inputs, exact writable paths (or read-only access), acceptance checks, stopping condition and evidence to return. Include the `SKILL.md` child limits. Posting, consent, commits and pushes stay with authorized hosts. A builder cannot supply independent review of its own work. Use fresh context for independent assignments and [model-routing.md](model-routing.md) for host parameters.

| Role | Coordinator supplies and verifies |
| --- | --- |
| Design child | Need, dimensions, primary evidence (read-only/scratch). Freeze before peer exposure. |
| Builder | Agreed behavior, exclusive paths and stopping condition. Return changed paths, checks with results, and open choices to the root for verification and integration. |
| Candidate reviewer | Pin, criteria, primary inputs, commands. Freeze before builder/peer results. |
| Process auditor | Audit question, interval, read-only Inbox/native commands. Freeze before prior conclusions ([stream reviews](review.md#stream-reviews)). |

## Dispatch and return

Post one unindented canonical `Delegation:` line per child (including re-reviews/audits) in the topic-linked Inbox post:

```text
Delegation: leaf=Deep model=<alias-or-id> effort=high child=<exact-native-ID>; reason=Check concurrent writes.
```

- Use `tier=<setting>` on Antigravity; `leaf=` is `Mechanical`, `Bounded`, `Deep`, or `Frontier`.
- **`child=` MUST be the exact native ID** (no slashes/nicknames) for `workstream-thread audit`. If dispatch returns only a symbolic path/nickname, report in prose first and post canonical `Delegation:` once native ID is known.
- Ask each DSH child to return its own exact `DSH_SESSION_ID` to the coordinator. Use that UUID verbatim for `child=`. If missing or not a canonical UUID, report the dispatch in prose. Never invent an ID or substitute the root session.
- When Claude Code withholds a child ID, use `child=host-redacted` with explicit `leaf=`, `model=`, `effort=`, `reason=`. Leave missing native settings unverified; keep withheld IDs out of Inbox.
- For Claude scratch cleanup, use literal paths or Python `pathlib`/`shutil`; shell variable + glob `rm` stalls background children on an interactive safety prompt even in bypass mode.
- Use `Delegation skipped: <assignment, prior evidence or limit, work outstanding>` only for equivalent prior evidence on that candidate or a capacity/permission limit. Honor no-delegation instructions and capacity limits. A coordinator's own probe never fills an independent role. If required independent review is unavailable, disclose the gap and hold publication.
- Stay open for running children; avoid unrelated wakes. At integration, state pin, findings, disposition, and `workstream-thread usage`. Use only `workstream-thread usage` or `audit` output for child metering, preserving scope and `unknown`/`incomplete` qualifiers and leaving unmetered children unverified even when delegation matches. Declare routing shortfalls before witnessed native start.

## Preserve the child's evidence

Freeze raw, unedited child returns before summarizing. Save substantive design, review, audit, or disagreement returns to [private stream storage](thread.md#private-artifacts) and attach the file with its SHA-256 to the topic-linked post (or cite native session + event range). Withhold fenced citations and attachments until release; freeze all first reports before cross-exposure. Before deleting scratch, open the saved copy of every patch, digest, check result and binary that is cited or still needed.

## Check a builder return

Verify against agreed acceptance checks. Request one specific correction for missing artifacts/checks before integrating; on unresolved verified failure, follow [escalation](model-routing.md#route-a-task).

## Disagreement

Reject material findings only with checkable evidence. Assign unresolved intra-host disputes to a fresh child. For cross-host disputes after first reports are fixed, coordinators relay the exact claim, frozen raw returns, and bounded question to read-only children, returning cited evidence while keeping originals intact.

## Gated orchestration authorization

Single children use normal delegation. For gated orchestration (Swarm, Workflow), a current-launch prompt grant in Claude suffices (including on resume). Otherwise (including manual joins), run `workstream config get orchestration`. Only the person sets `allow`. On `ask`, route one `:::question` via `agy` and continue unblocked work. Even `allow` respects native approval and capacity limits.
