# Sources for writing and review methods

Use these sources only to investigate a method. Establish project behavior and authority from project evidence. The bundled files under `sources/` are snapshots. Consult the original for current practice and check its license before reusing substantial material.

## Choosing what to write

- [Cogo, Xia, and Hassan on Rust](sources/cogo-xia-hassan-3546945.pdf) compare topics in developer questions and documentation. Search [the text](sources/cogo-xia-hassan-3546945.txt) for “topical alignment”. Use the mismatch to prioritize investigation. Topic frequency alone cannot establish what this reader understands.
- [Diátaxis](https://diataxis.fr/) distinguishes learning, doing, lookup, and understanding. The [explanation snapshot](sources/diataxis-explanation.txt) works independently of the optional framework checkout. Use these distinctions to choose what belongs in a passage. An RFC may also need a decision.
- Google's notes on [audience](sources/google-tech-writing-audience.txt) and [long documents](sources/google-tech-writing-documents.txt) help identify prerequisites and scope. [Software Engineering at Google, chapter 10](sources/software-engineering-at-google-docs-ch10.txt) discusses design review and maintenance.

## Framing decisions

- Compare the [Rust RFC template](sources/rust-rfc-0000-template.md) on guide and reference explanations with [PEP 1](sources/pep-0001.txt) on who decides. Neither process binds another project.
- [Nygard's account](sources/nygard-documenting-architecture-decisions.txt) and [ADR outline](sources/nygard-adr-template.md) illustrate how to preserve one choice and its consequences. The [ADR collection](sources/architecture-decision-record-practice.md) offers alternatives.
- [RFC 2119](sources/rfc2119.txt) defines requirement levels for specifications that adopt them. Search for “Imperatives” before assigning strict language.

## Interpreting checks

- [Dagenais and Robillard](https://www.cs.mcgill.ca/~martin/papers/tse2014.pdf) found recurring groups of documented code elements in four Java projects. Siblings suggest places to look. Inclusion still depends on the reader's task.
- [Tan and colleagues](https://www.eecg.toronto.edu/~yuan/papers/icomment.html) found both code and comment defects in four codebases. A discrepancy needs investigation. Their rates do not generalize to design proposals.
- [Yu and colleagues, 2026 preprint](https://arxiv.org/abs/2604.05955) compared passing tests with compliance under a model-based assessment of design constraints. Check significant constraints separately. A model judgment alone cannot settle the intended contract.
