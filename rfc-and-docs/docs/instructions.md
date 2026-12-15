# What travels with an instruction?

Imagine a migration guide that says “Replay last month's export.” Two pages earlier, a warning explains that the new importer clears a label whenever it encounters a blank cell. Old exports used blanks for missing data. Someone who opens the guide at the replay step can follow it perfectly and still lose labels.

Where does that warning belong? Several traditions in technical writing give different ways to think about the unit a reader encounters.

## A page, a block, a topic, a purpose

[Tracey, Rugh, and Starkey's STOP method](https://www.iufro.org/media/images/fileadmin-old/uploads/media/Storyboarding_Original__Tracey-Rugh-Starkey_1965.pdf) organized reports and proposals around a physical constraint. One theme and its associated figure fit on two facing pages. A writer could see at a glance whether the figure explaining a claim would disappear when the reader turned the page.

[Robert Horn's account of Information Mapping](https://faculty.washington.edu/farkas/TC510-Fall2011/Horn-StructuredWritingParadigm.pdf) works at a finer scale. A definition, an example, and a counterexample can be separately labeled blocks. That makes it possible to find the example quickly. It also raises a practical question for our importer. Does the example identify the file format it assumes?

[OASIS DITA](https://docs.oasis-open.org/dita/v1.2/os/spec/archSpec/dita_technicalContent_InformationTypes.html) gives authors distinct document types for concepts, tasks, and reference material, among others. [Diátaxis](https://diataxis.fr/) starts with the reader's purpose, distinguishing someone learning a skill from someone applying it to a task. These are parallels in how authors divide material. The resemblance alone gives no evidence that Procida derived Diátaxis from any of the earlier approaches.

## Where an agent starts reading

Two 2026 preprints offer reasons to look beyond the main guide. [Gao and Chen, tables 1 and 7](https://arxiv.org/html/2608.20195v1) counted 3,033 documentation interactions across 557 coding sessions. Agent instructions and working notes accounted for 60.5% of interactions, including edits. Restricting the count to consultation gave 57.4%. Tool events tell us which files agents encountered. They cannot tell us whether an agent understood the warning.

[Hereiz and colleagues, table 8](https://arxiv.org/html/2608.28497v1) examined 64 sampled pull requests where scripts and Markdown in skill directories changed together. In 50, they identified a functional connection. In 17 the script's logic or output changed while its invocation stayed the same. A command can survive a migration intact even as its instructions become dangerous. The sample cannot tell us how often a script changed without a needed edit.

For the hypothetical importer, I would put this beside the replay step, including wherever an agent is told to invoke it.

> Check the export format before replay. In old exports a blank cell means “unknown”. The new importer would erase the existing label. Convert those cells to omitted fields before importing.

That last sentence assumes omitted fields preserve labels. I would test that assumption on a copy containing one existing label before publishing the advice. The full migration rationale can live elsewhere. A reader arriving mid-page has enough information to spot the risk and check the proposed remedy.
