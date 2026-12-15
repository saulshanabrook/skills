# What can a document actually tell us about a system?

Independent research memo • December 14, 2026

**Start with a prediction two reasonable readers might make differently.** When an agent says a change is “compatible,” which input survives which path? Let the reviewer predict the outcome. Then show the evidence and ask whether the observed result is acceptable. This separates understanding the code from agreeing to a commitment.

## A small experiment

An older relay understands only field 1, an integer ID. A newer sender adds integer field 2. It sends ID 3 and extra 7. A newer recipient inspects the result after the relay. The [proto3 guide](https://protobuf.dev/programming-guides/proto3/#unknowns) flags two ways of losing unknown fields. I ran the following comparison on Python protobuf 6.33.5 with both upb and pure Python. The two backends agreed.

| Old relay operation | ID | Extra read by new recipient |
|---|---:|---:|
| Parse and serialize binary | 3 | 7 |
| CopyFrom the parsed message | 3 | 7 |
| Construct a new message from known fields | 3 | 0 |
| Convert through ProtoJSON using old schema | 3 | 0 |

Zero is the default read after losing the value. The last path first parses binary with the old schema, then emits JSON. Feeding a new JSON key directly to an old parser is a different experiment. See the [ProtoJSON guide](https://protobuf.dev/programming-guides/json/). A check limited to the ID would pass in every case. The reader has a real choice about whether the promise covers relays that reconstruct messages. This fixture says nothing about which paths the project uses, or about byte-for-byte identity.

<details>
<summary>Reproduce the relay experiment with Python and uv</summary>

Save this as `relay.py`. The two descriptor pools let the sender and relay use different versions of the same message.

```python
from google.protobuf import descriptor_pb2, descriptor_pool, json_format, message_factory

versions = []
for names in [("id",), ("id", "extra")]:
    schema = descriptor_pb2.FileDescriptorProto(name="sample.proto", syntax="proto3")
    item = schema.message_type.add(name="Item")
    for number, name in enumerate(names, 1):
        item.field.add(name=name, number=number, type=descriptor_pb2.FieldDescriptorProto.TYPE_INT32)
    pool = descriptor_pool.DescriptorPool()
    pool.Add(schema)
    versions.append(message_factory.GetMessageClass(pool.FindMessageTypeByName("Item")))

Old, New = versions
old = Old.FromString(New(id=3, extra=7).SerializeToString())
copied = Old()
copied.CopyFrom(old)
for path, message, expected in [
    ("binary", old, 7),
    ("copy", copied, 7),
    ("known fields", Old(id=old.id), 0),
    ("json", json_format.Parse(json_format.MessageToJson(old), Old()), 0),
]:
    result = New.FromString(message.SerializeToString())
    print(path, result.id, result.extra)
    assert (result.id, result.extra) == (3, expected)
```

Run once per backend.

```sh
for backend in upb python; do
    PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION=$backend uv run --no-project --with protobuf==6.33.5 python relay.py
done
```

</details>

## How much of the implementation must the reviewer reconstruct?

[Naur (1985), §§3–5](https://doi.org/10.1016/0165-6074(85)90032-8) draws on Ryle to argue that being able to explain and extend a program depends on knowledge people build. His argument gives a reason to test a change of circumstances. [Pennington (1987)](https://www.cs.kent.edu/~jmaletic/cs69995-PC/papers/pennington87.pdf) found early emphasis on procedures in two programmer studies (80 and 40 participants), with later understanding sensitive to task. [Tao et al. (2012)](https://www.microsoft.com/en-us/research/wp-content/uploads/2016/07/howdosoftwareengineersunderstandcodechanges_fse2012.pdf) found difficulty assessing completeness, consistency and risk to other components at Microsoft. These are different tasks and eras. Try explaining the user goal alongside the mechanism and naming the first downstream observer who can detect a mistake.

[Zave and Jackson (1997)](https://www.cse.msu.edu/~chengb/RE-491/Papers/dark-corners-re-zave-jackson.pdf) distinguish the required outcome, assumptions about the world, and what the machine can control. A sender alone cannot guarantee what a relay preserves. [Gotel and Finkelstein (1994)](https://csis.pace.edu/~ogotel/research/GOTEL94%20An%20Analysis%20of%20the%20Requirements%20Traceability%20Problem.pdf) distinguish the origin of a requirement from its later realization. Follow both directions. Who needs the value preserved, and which path could lose it?

[Mäder and Egyed](https://doi.org/10.1007/s10664-014-9314-z) report that 71 participants working on maintenance tasks across two projects were 24% faster on average with traceability and produced 50% more correct solutions. They sketched solutions with links supplied. This leaves the cost of creating reliable links unresolved. [Kong et al.](https://selab.netlab.uky.edu/homepage/publications/re2012-fallibility.pdf) separate valid links people never saw from ones they rejected. A reviewer needs a way to discover omissions outside the author's list.

## Can the mirror be automated?

[Software reflexion models (1995)](https://www.cs.ubc.ca/~murphy/papers/rm/fse95.html) provide the closest operational precedent. Sketch expected relationships, map source entities to the sketch, extract actual relationships, then examine agreements, unexpected connections and missing ones. The mapping itself is a third claim. [Rosik et al., §5.3](https://ppig.org/files/2009-PPIG-21st-rosik.pdf) report three misunderstandings around mappings that could conceal violations. The [commercial case study](https://doi.org/10.1002/spe.999) also found that detection alone did not lead to repair. Ask what the mapping excludes before accepting a clean comparison.

Litmaps led forward to [Codeling](https://doi.org/10.1007/978-3-030-58617-1_6), which embeds architectural information in code and can propagate modeled changes back, and [InMap](https://annals-csis.org/Volume_35/drp/pdf/5070.pdf), which evaluated partial feedback using existing expert mappings on six Java systems. That experiment measures recommendation performance. The [practice study](https://doi.org/10.1007/s10664-017-9515-3) and [industrial reality check](https://doi.org/10.1007/s10270-022-01000-5) report adoption friction. A [2026 proposal](https://arxiv.org/abs/2606.27045) explicitly reuses reflexion models for agent workflows and acknowledges late binding. Automate stable, extractable relationships. Preserve an independent source for why the relationship is required. A perfectly synchronized model would still reproduce a mistaken premise.

Two recent approaches help distinguish synchronization from preserving meaning. [Natural Language Outlines](https://arxiv.org/abs/2408.04820) proposes edits in both directions and evaluates the initial generation of outlines. [Grynets et al. (2026 preprint)](https://arxiv.org/abs/2608.21208) found that specifications used to migrate SQL could perform differently when passed to another coding agent. Syntax validity and structural similarity cannot establish equivalent behavior. For an agent handoff, keep a distinguishing input and expected observation alongside the prose, and have the receiver check the result.

## How do people who disagree share a document?

[Star and Griesemer (1989)](https://doi.org/10.1177/030631289019003001) studied museum work across communities. [Star (2010)](https://doi.org/10.1177/0162243910377624) cautioned against reducing the idea to different interpretations alone. [Lee (2007)](https://doi.org/10.1007/s10606-007-9044-5) observed exhibit designers using artifacts to negotiate the working rules themselves. By analogy, the private proposal may change what counts as compatibility. The public proposal needs to explain which interpretation won and what remains open.

In software, [Wohlrab et al.](https://doi.org/10.1002/smr.2166) studied shared engineering artifacts. [Ouriques et al. (2023)](https://doi.org/10.1016/j.infsof.2023.107170) connect unreliable content with workarounds. A [2026 guideline study](https://doi.org/10.1007/s10664-026-10847-x) reports favorable practitioner responses alongside time and terminology costs. Ask what each party will do with the artifact. In this example a maintainer can locate the lossy transformation, a user can decide whether to upgrade, and a reviewer can challenge the promise.

## Does an agent explanation improve judgment?

[TiCoder](https://arxiv.org/abs/2404.10100) found better evaluation of generated code in a 15-programmer interactive test study. Its larger generation benchmark simulated user feedback. [Kaufman et al. (2026 preprint)](https://arxiv.org/abs/2607.08885) found that 86 Python programmers judged correct assertions accurately 74% of the time and incorrect ones 49% of the time. Confidence was similar. Poor explanations could compound the error. In a [34-person code review study (preprint), Tables 3 and 5](https://arxiv.org/abs/2607.24601), participants reported higher trust with full explanations and agreed more often with moderate feedback, each compared with no explanation. The two explanation conditions did not differ significantly from each other after correction. Neither measure establishes correctness. [Buçinca et al.](https://doi.org/10.1145/3449287) found that requiring deliberation can reduce overreliance in another domain at a cost in user preference. Reserve effort for disputed or consequential commitments. These studies do not establish the effect of a full agent-written RFC on a human reviewer.

## What does cybernetics add?

[Wang et al., §§2 and 5](https://arxiv.org/abs/2605.10754v1) explicitly develop ideas from Wiener and Ashby, including feedback and requisite variety. Their research workflow asks what new evidence changes. [Conant and Ashby](https://doi.org/10.1080/00207727008920220) analyze optimal simple regulators under assumptions. [Virgo et al.](https://arxiv.org/abs/2508.06326) question generalization and give a different result about an observer's interpretation. Neither proves an RFC must replicate code. A useful analogy is to keep the intended outcome, observations, and ability to revise connected. When a mismatch appears, preserve the counterexample. Fix the description if it misreports behavior, flag a defect if behavior breaks an accepted promise, and reopen the decision if the promised outcome no longer fits. Only the responsible party can authorize a change in scope.

## Search boundary

Started with Agent Cybernetics, Naur, code comprehension, conformance, traceability, reviewer trust and contrary findings. Followed bibliographies and later studies, including automated mapping, intent clarification and boundary negotiation. Litmaps round one used nine seeds, the first 50 results in each of references, citations and post-2019 citation-connected rankings. A second query used four discoveries and returned 30 related records. The samples overlap and rankings depend on the seeds. The search returned candidates that were screened for relevance. Only selected papers received detailed review. No systematic coverage or universal effect is claimed.
