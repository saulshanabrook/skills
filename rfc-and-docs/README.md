# RFC & Technical Docs

Use [`$rfc-and-docs`](SKILL.md) to write, edit, or audit a technical document. You can start with a problem, an existing draft, or a code change. For example, “Draft an RFC for changing import defaults. Show what happens when someone replays an old export.” For a smaller task, try “Check the import example against the CLI and fix only that paragraph.”

## Research behind the skill

These essays preserve the research behind the workflow, including disagreements, examples and open questions. The suggested review techniques are proposals for practice.

| If you want to know… | Start here |
| --- | --- |
| How does a reader learn enough to spot a problem? | [Teaching, Diátaxis and reader feedback](docs/pedagogy.md) traces Procida’s accounts and compares them with research on minimal instruction and examples. |
| How can someone challenge a proposed design? | [Design rationale and deliberation](docs/rationale.md) follows arguments from informal discussion to a recorded decision across RFCs, RFDs and PEPs. |
| What can we measure when the document and code differ? | [Empirical documentation research](docs/empirical.md) distinguishes missing coverage, false alarms, code defects and the limits of automated evaluation. |
| How could an agent help someone audit the design? | [Comparing a design with its implementation](docs/mirror.md) connects cybernetics and architecture research to a reproducible protobuf example. |
| What happens when someone reads only part of the document? | [What travels with an instruction?](docs/instructions.md) compares structured writing with studies of how coding agents find and maintain instructions. |

One question runs through the essays. **Can a reader predict what will happen when a condition changes, and explain whether that outcome is acceptable?** A reviewer might agree that a relay preserves a message, then discover that one path silently discards information. The prediction tests comprehension. The decision about what to preserve requires a reason and someone responsible for making it.

## Scope

The December 2026 review followed references backward, later citations forward, and related work across disciplines. It includes primary project records, controlled studies, field observations, preprints and practitioner accounts. The essays describe what the studies measured and where comparisons break down. No study in this set establishes an optimal structure for agent-written RFCs.

The [source pack](references/source-pack.md) maps earlier material to the skill. The essays can be read independently of the downloaded research collection.

## Five starting points for further reading

- [Farkas and Williams on Carroll’s *The Nurnberg Funnel*](https://faculty.washington.edu/farkas/dfpubs/Farkas-Williams-CarrollsNurnbergFunnel.pdf) challenge the generality of minimalist instruction. Read their critique alongside the experiments in the teaching essay.
- [*Docs for Developers*, second edition](https://link.springer.com/book/10.1007/979-8-8688-2509-5) offers a practitioner’s route through feedback, measurement, organization and maintenance in chapters 8–11.
- [Tyree and Akerman](https://doi.org/10.1109/MS.2005.27) explain how documenting major decisions can make the reasoning visible to stakeholders.
- [Kruchten, Capilla and Dueñas](https://doi.org/10.1109/MS.2009.52) treat decisions as an architectural view in their own right. A diagram of the resulting components alone can lose the reasons for their boundaries.
- [Kawamoto and Almeida Junior](https://infocomp.dcc.ufla.br/index.php/infocomp/article/download/275/260) ask how to preserve discarded alternatives in ERP design without overwhelming the people doing the work.
