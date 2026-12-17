---
name: guided-local-review
description: Prepare a local VS Code walkthrough of a code change with topic-based CodeTour stops, the full Git diff and exportable Local Review comments. Use to present a cross-cutting change to a human reviewer or choose between review chapters and a stack of independent changes.
---

# Guided local review

Start from the decision the reviewer has to make. Pin the comparison they asked for. Record the exact base and reviewed commits, any local changes in scope, and what the reviewer already knows. A revision against a prior review and a full comparison against main answer different questions.

## Choose the unit

Prefer a stack when each change can build, be understood and land independently. For a coupled change, keep one complete diff and guide the reader through it by topic. A request for a reading order alone gives no reason to rewrite history.

Open [the research notes](references/source-pack.md) only to check the evidence for these choices or cite it. Studies of file order and change decomposition leave the choice of stack or chapters dependent on the change.

## Design the route

- Lead with the caller. Show one observable result and ask what happens if one condition changes. Give the reviewer a small example they can run or a test they can inspect.
- Start with the highest-consequence behavior. Put a caller, its check and the mechanism that explains it in the same chapter. In a cross-language change, follow the same value across the boundary.
- Visit each relevant hunk once. A large file can supply several chapters. Revisit a function only when a different part answers a new question. Link back when a later step depends on something already covered.
- Explain the motivation or invariant at each stop. Let the editor show the code. Account for changed types, imports, configuration, docs, migrations and deleted files even when no call leads to them. Use a compact path index for mechanical changes.
- Read the route as a newcomer. If a claim and a test disagree, flag the discrepancy. Keep review findings distinct from navigation. Preserve a read-only scope.

## Prepare and check the workspace

Open [VS Code tooling](references/vscode-tooling.md) when creating a tour, setting up a diff or comparing editor options.

Use a disposable copy when Source Control should show the change immediately. For an existing checkout, check the actual branch comparison and preserve the user's edits, exclusions and review notes. Keep transient tour files out of the submitted diff.

Resolve anchors against the exact reviewed bytes. Validate each tour against the installed schema. Check every file, line and optional selection against the intended code, the primary entry point, and each next-tour link. Check that every changed path is reachable from the guide or its index. Verify the full diff even when the walkthrough deliberately samples it.

Give the reviewer the folder to open, where to start, how to see the whole diff, and how to add and export a note. Identify both revisions and any limits on Git metadata or editor testing. Leave existing reviews intact when preparing another revision.
