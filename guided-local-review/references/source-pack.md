# Evidence for guiding a local review

Use the findings below to choose a reading order or explain the limits of the evidence. None of these studies directly compares a stack of independently shippable pull requests with a CodeTour over the final diff.

## Which file should come first?

- Fregnan et al., [First come first served](https://doi.org/10.1145/3540250.3549177) (ESEC/FSE 2022), found earlier files received more comments in 219,476 Java pull requests. In a separate experiment with 106 participants, moving a file from first to last reduced detection odds for one seeded defect by 64%. The second defect showed no position effect.
- Bagirov et al., [Assessing the impact of file ordering strategies](https://doi.org/10.1145/3593434.3593462) (EASE 2023), found a similar comment bias in IntelliJ IDEA. Their [evaluation](https://arxiv.org/pdf/2306.06956#page=4) ranked files that had received comments. Comments are an imperfect indicator of review importance.
- Rahman et al., [Breaking the Alphabet](https://doi.org/10.1145/3744916.3787838) (ICSE 2026), surveyed 1,355 developers across 182 projects. In the [detailed results](https://arxiv.org/pdf/2609.04207#page=4), 57.6% preferred an alternative to alphabetical order. Of 1,069 respondents to a separate question, 109 rated alphabetical order optimal. The estimated preference for customizable ordering came from a model.
- Rahman et al., [Does Order Matter?](https://arxiv.org/html/2609.22610v1) (2026 preprint), mined 330,343 multi-file pull requests. Their analysis of files modified again uses later bug-fix involvement as a proxy. It cannot establish that a reviewer overlooked a specific defect because of its position.

For a review, give the riskiest behavior early attention and make it easy to change the route. File position alone cannot tell you which code needs review.

## What context does a reviewer need?

- Gullstrand Heander, Söderberg and Rydenfält, [Code review as decision-making](https://doi.org/10.1007/s10664-025-10791-2), observed ten developers across 34 reviews. Reviewers first established context and rationale, then followed relationships, inspected definitions and checked behavior.
- Baum, Schneider and Bacchelli, [On the optimal order of reading source code changes for review](https://doi.org/10.1109/ICSME.2017.28) (ICSME 2017), proposed keeping related change parts together to reduce switching.
- Di Biase et al., [The effects of change decomposition on code review](https://pmc.ncbi.nlm.nih.gov/articles/PMC7924728/) (PeerJ Computer Science 2019), found fewer false positives and more context searches after decomposition in a controlled experiment. They found no measured improvement in detected defects or understanding of rationale.

For a review, show a small example and its motivation first. Keep the full diff and nearby definitions within reach even when the review is split.

## Where should a topic end?

- Barnett et al., [Helping developers help themselves](https://doi.org/10.1109/ICSE.2015.35) (ICSE 2015), and Tao and Kim, [Partitioning composite code changes](https://doi.org/10.1109/MSR.2015.24) (MSR 2015), explored tools for separating related edits within a changeset.
- Shen et al., [SmartCommit](https://doi.org/10.1145/3468264.3468551) (ESEC/FSE 2021), evaluated interactive, graph-based splitting with 83 engineers over nine months. Its focus was organizing the author's commits.
- Gyawali, Hayatpur and Polikarpova, [CG-Diff](https://arxiv.org/html/2609.32057v1#S3.SS1) (2026 preprint), found that at least half of the changed functions participated in call clusters in 39.6% of 7,490 eligible Python pull requests. Cross-file observations came from a separate manual sample of 15. Seven developers tried the interface. Repeated functions could disorient readers and edits outside functions were easy to overlook.

For a review, use call paths to find a topic, then check for related type, configuration, test and documentation changes. Give each hunk a clear home and link to it from other topics.
