# Delegation and Child Orchestration

*Read before dispatching or integrating a child.*

The [authority and routing rules](../../../SKILL.md#authority) apply at every host. Give a child its role, bounded question, acceptance evidence, allowed writes or read-only scope, and the authority and access limits in the entrypoint. Supply the minimum primary material needed, using a fresh context for independent work. Use one builder for coupled changes. Add children for distinct deliverables, disjoint writes or independent checks. Apply the [model and effort guide](model-routing.md) to the native call. A fresh Codex brief uses `fork_turns="none"` with model and effort overrides. Full-history forks inherit both. Claude takes a supported model alias and effort where callable. Antigravity takes a child tier and has no per-call effort. Record a permitted fallback or an unavailable required setting.

| Role | What the coordinator supplies and verifies |
| --- | --- |
| Design child | The need, open dimensions and primary evidence. May run read-only commands and scratch probes without mutating the repo. Return a frozen piece before exposure to peers' proposals. |
| Builder | Agreed behavior, an isolated write set and acceptance checks. Return changed paths, checks run and remaining choices. |
| Candidate reviewer | The same pinned candidate, acceptance criteria, primary inputs and commands to run. Each reviewer establishes its own result before receiving builder results or peer findings. |
| Process auditor | The audit question, interval, read-only sources and commands for obtaining the Inbox and native evidence. Let the auditor assess those records before reading prior audit conclusions. See the [closing sequence](review.md#stream-reviews) for coverage. |

## Dispatch and return

In the host's topic-linked Inbox post, record the bounded assignment and the candidate or inputs. Record one unindented canonical `Delegation:` line per child, including re-reviews and audits, at dispatch. Add the native child ID when it becomes available. Use `Delegation: leaf=Deep model=<alias-or-id> effort=high child=<native-id>; reason=Check concurrent writes.` For Antigravity use `tier=<setting>` in place of model and effort. Use Mechanical, Bounded, Deep or Frontier for the routing leaf. Put the assigned role in the brief and use the native child ID for `child=`. Claude dispatches warn on a task nickname. Give the evidence for escalation and identify any fallback used. `workstream-thread post` and `workstream-thread piece` add the current route-table pin to canonical records that omit it, preserve supplied pins and warn on stderr about malformed delegation records. Use `Delegation skipped: <exact assignment, prior independent evidence or limit, work outstanding>` only for equivalent prior independent evidence on the same job and candidate or a capacity or permission limit. The coordinator's own probe cannot fill a required independent role.

Stay open to collect running children rather than ending a turn on a progress update alone; if a turn must yield for an asynchronous child notification, avoid unrelated peer wakes that drop the child wait.

At integration, identify the return, input pin, stage, findings and disposition. Cite `workstream-thread usage` for child counts, native settings, elapsed time and usage. Audit reports a routing shortfall only when the declaration precedes the witnessed native start. A below-table label posted after a witnessed return is a label mismatch. Between those times, or with insufficient timing evidence, the shortfall is unverified.

## Preserve the child's evidence

Freeze the raw, unedited child return before summarizing or responding to it. Attribute it to the producing host, child and assignment. Keep a private snapshot or a stable native transcript excerpt identified by session and event range. For a substantive design, review or audit return, or other evidence used to settle a disagreement, cite its durable path and content digest (for example SHA-256 of the saved bytes) in the topic-linked host report, with a short summary and the coordinator’s disposition. Keep the full return at that location. Keep private material in the [stream workspace](thread.md#private-artifacts). Where access is fenced, withhold the citation or attachment from excluded readers until release. Freeze all independent first reports before exposing any to one another. Blind-evaluation inputs, answers and transcripts revealing holdouts stay fenced until slice close.

## Check a builder return

Verify it against the agreed evidence. If a missing artifact or incomplete check makes it unusable, request that specific correction once; keep it out of integration until it is checkable. If a material acceptance failure is verified and unresolved, use the [model and effort escalation rule](model-routing.md#route-a-task) and pass the observed and expected results to the fresh child.

## Disagreement

Report material findings the coordinator rejects with reasons and checkable evidence. For an unresolved material disagreement within one host, assign the disputed question to a fresh child there and verify its result. When *different hosts* still disagree on a material claim, their coordinators relay the precise disputed claim, attributable frozen evidence and a bounded question to their own children after first reports are fixed. The receiving children work read-only and inspect the frozen raw returns themselves. Coordinator summaries supply context only. Return the resulting evidence through the same coordinators, citing the originating and responding reports. Keep the original findings intact. Routine agreement needs no relay. Coordinators retain consent, sign-off and escalation to the person.

In the first run's process review, check whether the cited material returns can be recovered and attributed, and whether blind fences held. Record the number of relays and whether an exchange exposed evidence or changed a conclusion. If there was no disagreement to relay, record zero.

## Gated orchestration authorization

For one bounded child use the host's native delegation permissions. Before gated orchestration such as Swarm or Workflow, check `workstream config get orchestration` in the current pane. Only the person sets standing authorization. For `ask`, route one question through the steward and continue unblocked work. Even `allow` stays within native approval and capacity limits. For a simpler acceptance probe, use the bounded child already responsible. [Model and effort guide](model-routing.md)
