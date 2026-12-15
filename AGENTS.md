# Maintaining this skill collection

## Structure and progressive disclosure
- Each top-level folder with `SKILL.md` is an independently installable skill. Keep its scripts,
  templates, assets, and references inside that folder; document prerequisites and preserve
  third-party licenses, notices, and checksums without altering bundled originals.
- Disclose detail progressively: keep `SKILL.md` lean and self-contained on the common path
  (crisp `name`/`description` triggers; compact body). Move mode-specific rules, schemas, and
  examples into `references/` behind explicit "open only when..." triggers.
- Separate agent runtime instructions (`SKILL.md`, `references/`) from maintainer rationale/history
  (`docs/`) and human guides (`README.md`); never link `SKILL.md` to maintainer `docs/`.
- Encode each fact once. Keep project/primary truth above external methodology, audit scaffolding
  (knowledge-unit maps, evidence matrices) out of final reader deliverables, and machine-specific
  absolute paths out of committed docs. Prefer relative paths or portable `$HOME` examples.
- Consolidate overlapping skills instead of keeping thin wrappers. No public users or versioned
  releases by default — remove replaced subcommands, flags, aliases, and dead paths directly and
  update internal callers, docs, and tests in the same commit instead of keeping deprecation aliases.

## Validation and empirical iteration
- Run `skill-creator` validation when available, exercise changed executable helpers with focused
  checks, and keep doc-integrity checks (links/anchors, word caps, live CLI/parser parity) green.
- Test the installed user path with real sanitized captures/fixtures and at least one
  counterexample rather than guessed formats; distinguish tested versions from actual minimums.
- Close the usage-feedback loop: when a user gives meta-feedback about a skill just used,
  distinguish reusable skill failures (missing or unclear guidance, helper bugs) from one-off task
  preferences. Fix and test the skill directly when authorized and uncontested; otherwise send a
  minimal, privacy-preserving reproducible example to its owning workstream or maintainer when
  authorized, keep one owner, and tell the user where it landed.
- Before adding rules, flags, or knobs from feedback: test deletion or unification first, compare
  default changes against the prior caller, and check both the triggering case and a contrasting
  case.
- For blind or paired evals, freeze blind inputs and controls before exposure, use an explicit
  pass bar, and claim only what the check actually measured. When trimming instructions, verify
  that displaced rules still have a clear owner and entry point.
- For manager changes, run `python3 -B -m unittest discover -s scripts -p test_skills.py -v`.
  Keep skill-specific ceremony out of shared instructions.

## Local installation, concurrent workstreams, and publishing
- Edit source folders directly. Installed symlinks point here; never maintain generated copies or
  commit caches, local configuration, bundled `.system` skills, plugin installations, or
  gitignored local source caches.
- When multiple workstreams or sessions share this checkout:
  - Agree on write ownership (one owning stream per skill) and isolate concurrent writers in
    separate `git worktree`s/branches or agreed disjoint paths; never switch branches or mutate
    the shared index/`HEAD` while another writer is active (worktree edits go live via symlinks
    only after merging to the main checkout).
  - Avoid running parallel heavy test suites on this machine (use serial runs such as `pytest -n 0`
    when coordinating).
  - Keep private notes, captures, evals, and message drafts in gitignored `.workstreams/<stream>/`,
    never loose in the repo root or inside a skill folder; stage Inbox inline preview images in a
    private non-hidden directory under `$HOME` because hidden dotfolders can be rejected.
- Preserve unrelated work. When publishing is authorized, inspect `git status`, staged files,
  outstanding local commits, and the diff:
  - Use `python3 scripts/skills.py publish SKILL -m "Message"` for selected skill folders (it
    stages all files under `SKILL/` and pushes `HEAD`), or stage explicit paths for
    collection-level changes (`AGENTS.md`, `README.md`, `scripts/`, `.github/`, `Formula/`).
  - A push also publishes earlier local commits on the branch — account for them first. Use normal
    pushes; if rejected, retain the local commit and report or reconcile the actual conflict (never
    reset or force-push).
