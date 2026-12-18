# API design lenses and primary-source grounding

These seven lenses ground API and boundary design critique in primary software-engineering literature. Use them as transferable diagnostic questions—not rigid dogma—to break fixation on an existing working structure and expose accidental complexity, leaked implementation secrets, and avoidable caller burden.

> **Verification note:** Quotations in quotation marks below were verified against primary-source texts, transcripts, or authoritative editions; paraphrases are unmarked.

---

## Seven orthogonal design lenses

### 1. Secret and representation hiding (boundary integrity)

- **Primary sources:**
  - **David L. Parnas (1972)**, *"On the Criteria To Be Used in Decomposing Systems into Modules,"* *CACM* 15(12): *"Every module in the second decomposition is characterized by its knowledge of a design decision which it hides from all others."* / *"1. A data structure, its internal linkings, accessing procedures and modifying procedures are part of a single module."*
  - **John Ousterhout (2018; 2nd ed. 2021)**, *A Philosophy of Software Design*, Ch. 5 (*Information Hiding (and Leakage)*): *"Information leakage occurs when a design decision is reflected in multiple modules."* / *"Back-door leakage like this is more pernicious than leakage through an interface, because it isn't obvious."*
  - **Butler W. Lampson (1983)**, *"Hints for Computer System Design,"* SOSP '83: *"Keep secrets of the implementation."* / *"Secrets are assumptions about an implementation that client programs are not allowed to make... In other words, they are things that can change; the interface defines the things that cannot change (without simultaneous changes to both implementation and client)."* / *"The interface between two programs consists of the set of assumptions that each programmer needs to make about the other program in order to demonstrate the correctness of his program."*
  - **Joshua Bloch (2006)**, *"How to Design a Good API and Why It Matters,"* OOPSLA '06: *"Implementation should not impact the API."*
  - **Hyrum's Law (Winters, Manshreck, & Wright, 2020)**, *Software Engineering at Google*: *"With a sufficient number of users of an API, it does not matter what you promise in the contract: all observable behaviors of your system will be depended on by somebody."*
  - **Vlad Khononov (2024)**, *Balancing Coupling in Software Design*: distinguishes **Intrusive Coupling** (*"using the upstream component's private interfaces or other implementation details that weren't meant for integration"*) from **Contract Coupling** across Integration Strength × Distance × Volatility.
- **Why violating it hurts:** Exposing *how* data is stored, indexed, scheduled, or represented—either in signatures or via back-door assumptions—couples every caller to an internal mechanism, causing change amplification and unknown unknowns whenever the implementation evolves.
- **Diagnostic questions:**
  1. *Secret-change test:* What internal decision (storage format, data layout, indexing scheme, execution order, or backend mechanism) would break callers—or silently misbehave—if replaced tomorrow?
  2. *Back-door audit:* Are multiple modules relying on an undocumented convention, naming pattern, ordering, or internal representation not owned by a single abstraction?

### 2. Essential vs. accidental and shadow state (single source of truth)

- **Primary sources:**
  - **Ben Moseley & Peter Marks (2006)**, *"Out of the Tar Pit"*: *"Only essential input data corresponds to essential state. All other data is part of accidental state..."* / *"All derived data is accidental state as it can always be re-derived."*
  - **Andy Hunt & Dave Thomas (1999; 2019)**, *The Pragmatic Programmer*, Ch. 2 (DRY): *"Every piece of knowledge must have a single, unambiguous, authoritative representation within a system."*
  - **Frederick P. Brooks, Jr. (1986/1987)**, *"No Silver Bullet"*: dividing software difficulties into *"essence—the difficulties inherent in the nature of the software—and accidents—those difficulties that today attend its production but that are not inherent."*
- **Why violating it hurts:** Mirror fields, client-side shadow tables, caches, and duplicated flags create cross-boundary synchronization invariants that drift silently across partial failures, retries, or branching lifecycles.
- **Diagnostic questions:**
  1. *Re-derivability test:* Which stored fields, flags, or client caches are derived copies of truth owned elsewhere—and if kept for measured speed, is synchronization completely encapsulated behind one owner?
  2. *Authority test:* When a fact or rule changes, is there one authoritative owner, or must multiple layers stay manually in sync?

### 3. Conceptual integrity, orthogonality, and unbraided concepts

- **Primary sources:**
  - **Frederick P. Brooks, Jr. (1975)**, *The Mythical Man-Month*, Ch. 4: *"Conceptual integrity is the most important consideration in system design. It is better to have a system omit certain anomalous features and improvements, but to reflect one set of design ideas, than to have one that contains many good but independent and uncoordinated ideas."*
  - **Rich Hickey (2011)**, *"Simple Made Easy,"* Strange Loop: *"So 'complect' actually means to braid together. And 'compose' means to place together."* / *"What matters for simplicity is that there’s no interleaving, not that there’s only one thing."*
  - **Daniel Jackson (2021)**, *The Essence of Software*, Ch. 7, 9, 11: *"Each concept is defined without reference to any other concepts, and can be understood in isolation."* / *"concept specificity: concepts and purposes are one-to-one."* / *"That each purpose should be delivered, avoiding redundancy, by at most one concept is surely plausible too: why waste effort?"*
  - **Hunt & Thomas (1999)**, Ch. 2: *"Two or more things are orthogonal if changes in one do not affect any of the others."*
  - **Edsger W. Dijkstra (1974)**, EWD447: *"'the separation of concerns', which, even if not perfectly possible, is yet the only available technique for effective ordering of one's thoughts, that I know of."*
- **Why violating it hurts:** Braiding unrelated dimensions prevents changing one axis without breaking another; maintaining overlapping routes or parallel types for the same purpose forces callers to learn arbitrary distinctions and maintain duplicate plumbing.
- **Diagnostic questions:**
  1. *Unbraiding test:* Can each exposed concept be explained in isolation with one clear purpose, or does it braid independent concerns that should compose instead?
  2. *Route unification test:* Are there two overlapping ways to accomplish the same user goal—and if so, is the split forced by an irreducible domain distinction or an accidental history of two implementations?

### 4. Deep modules and pulling complexity downwards

- **Primary sources:**
  - **Ousterhout (2018/2021)**, Ch. 4, 6, 7, 8, 9:
    - *"A shallow module is one whose interface is complicated relative to the functionality it provides."*
    - *"The sweet spot is to implement new modules in a somewhat general-purpose manner."*
    - *"Each layer provides a different abstraction from the layers above and below it."*
    - *"Most modules have more users than developers, so it is better for the developers to suffer than the users."*
    - *Conjoined methods:* *"two methods have so many dependencies that it’s hard to understand the implementation of one without understanding the implementation of the other."*
  - **Bloch (2006)**: *"Conceptual weight more important than bulk"* / *"When in doubt, leave it out"* / *"Don't Make the Client Do Anything the Module Could Do."*
  - **Joel Spolsky (2002)**, *"The Law of Leaky Abstractions"*: *"All non-trivial abstractions, to some degree, are leaky."* (An abstraction that leaks its mechanism on the common path adds surface without hiding complexity.)
- **Why violating it hurts:** Shallow wrappers, pass-through methods, temporal splits (forcing callers through multi-step rituals), and configuration-knob proliferation push complexity onto every caller.
- **Diagnostic questions:**
  1. *Caller-burden test:* What setup rituals, polling, sequencing rules, or boilerplate must callers perform that the module already has enough context to absorb?
  2. *Depth test:* Does each layer or wrapper hide real complexity behind a meaningfully different abstraction, or is it a shallow pass-through that can disappear?

### 5. Lifecycle, mutability, and state-space discipline

- **Primary sources:**
  - **Bloch (2006)**: *"Classes should be immutable unless there's a good reason to do otherwise."*
  - **Hickey (2011)**: *"State is Never Simple"* / *"Complects value and time."*
  - **Moseley & Marks (2006)**: *"In most of this paper when we refer to 'state' what we really mean is mutable state."*
  - **Yaron Minsky (2010/2011)** (*Effective ML* / *ACM Queue*): **"Make illegal states unrepresentable"**—use types and constructor boundaries so invalid combinations cannot be constructed.
  - **Alexis King (2019)**, *"Parse, don't validate"*: *"Really, a parser is just a function that consumes less-structured input and produces more-structured output."*
- **Why violating it hurts:** Mid-lifetime setters, multi-phase initialization, and loosely constrained option bags expand the valid-interaction matrix combinatorially and force reconciliation logic throughout the implementation.
- **Diagnostic questions:**
  1. *Illegal-state test:* Can callers construct or mutate objects into partially initialized, stale, or contradictory states that constructors or types could forbid?
  2. *Mutability justification test:* Which setters or mutable phases genuinely require mid-lifetime change for real callers, versus being simpler and safer when fixed once at construction?

### 6. Boundary and error-model cleanliness

- **Primary sources:**
  - **Ousterhout (2018/2021)**, Ch. 10 (*Define Errors Out of Existence*): *"Exception handling is one of the worst sources of complexity in software systems."*
  - **Bloch (2006)**: *"Fail Fast – Report Errors as Soon as Possible After They Occur."*
  - **King (2019)**: *"Parsing avoids this problem by stratifying the program into two phases—parsing and execution—where failure due to invalid input can only happen in the first phase."*
  - **Lampson (1983)**: *"Handle normal and worst case separately as a rule, because the requirements for the two are quite different: the normal case must be fast; the worst case must make some progress."* / *"Get it right. Neither abstraction nor simplicity is a substitute for getting it right."*
- **Why violating it hurts:** Ambiguous error boundaries (such as conflating ordinary non-matches with caller/callback failures) spawn special-case workaround methods, while under-validated inputs fail far from the boundary after partial side effects.
- **Diagnostic questions:**
  1. *Error-elimination vs. fail-fast test:* Should an exposed error or special-case method be defined out of existence by a cleaner return contract, or is it invalid input that should fail fast once at the outer boundary?
  2. *Collision test:* Where a special path exists, which two caller-indistinguishable cases forced it—and would a cleaner contract eliminate that collision?

### 7. Legibility, cognitive load, and honest simplicity

- **Primary sources:**
  - **C. A. R. Hoare (1980/1981)**, *"The Emperor's Old Clothes"*: *"There are two ways of constructing a software design: One way is to make it so simple that there are obviously no deficiencies, and the other way is to make it so complicated that there are no obvious deficiencies. The first method is far more difficult."*
  - **Dijkstra (1975)**, EWD498: *"Simplicity is prerequisite for reliability."*
  - **Brian W. Kernighan & Rob Pike (1999)**, *The Practice of Programming*: *"...simplicity, clarity, generality—that form the bedrock of good software."*
  - **Ousterhout (2018/2021)**, Ch. 2: *"Complexity is caused by two things: dependencies and obscurity."* / *"Sometimes an approach that requires more lines of code is actually simpler, because it reduces cognitive load."*
  - **Artem Zakirullin (2024–2025)**, *Cognitive Load is What Matters*: minimizing *extraneous* cognitive load (non-local invariants and author quirks exceeding ~4 working-memory chunks).
  - **Kent Beck (1999)**, *Extreme Programming Explained* (Four Rules of Simple Design, in priority order): passes tests, reveals intention, no duplicated logic, fewest elements.
- **Diagnostic questions:**
  1. *Local-reasoning test:* How many files, hidden invariants, or implicit ordering rules must a reader hold in working memory to use this interface safely?
  2. *Obvious-correctness test:* Is the design simple enough that misuse or defects would be obvious?

---

## Why reviewers miss deep leaks—and counter-frames that break lock-in

Empirical studies show design discussions account for only ~9–14% of pull-request review comments (Zanaty et al., ESEM 2018), ~70% of observed developer actions exhibit anchoring, fixation, or confirmation bias (Chattopadhyay et al., ICSE 2020), and missing cross-file rationale degrades review depth (Ebert et al., EMSE 2021). Reviewers anchor inside the author's chosen boundary, rationalize incremental leaks as minor (Ousterhout Ch. 2.4/3), confuse *familiar/easy* with *unbraided/simple* (Hickey 2011), and accept temporal splits as natural (Parnas 1972; Ousterhout Ch. 5.3).

| Lock-in trap | Canonical counter-frame | Concrete review move |
| --- | --- | --- |
| Anchoring on the first working boundary | **Ousterhout's "Design It Twice" (Ch. 11)** | Sketch one materially different contract or representation before polishing the presented one, and compare caller burden. |
| Rationalizing leaked internals as minor | **Parnas's Secret Inventory (1972) + Hyrum's Law (2020)** | List every implementation detail callers can observe or must assume; assume each becomes permanent; flag every item that does not belong on that list. |
| Missing invisible cross-module coupling | **Lampson's Assumption Audit (1983) + Back-Door Leakage (Ousterhout Ch. 5)** | Enumerate every assumption caller and callee share for correctness; challenge every assumption about *how* rather than *what*. |
| Accepting parallel routes for the same task | **Brooks (1975) + Jackson's Specificity (2021, Ch. 9)** | Name the single purpose of each concept and check whether another route already serves it; trace what vanishes if unified. |
| Defending cached or mirrored client state | **Moseley & Marks (2006) + Lampson (1983)** | Check whether the state can be re-derived or owned solely by the lower layer; if retained for measured speed, verify callers cannot observe staleness or break its sync. |
| Confusing thin wrappers with modularity | **Ousterhout Ch. 4/8 + Bloch (2006) + Zakirullin (2024)** | Check whether a boundary subtracts more mental chunks from callers than it adds in concepts and indirection. |

**Tradeoff guardrail (Lampson 1983 + Khononov 2024):** Neither minimalism nor abstraction is an end in itself (*"Neither abstraction nor simplicity is a substitute for getting it right"*), and coupling matters in proportion to integration strength × boundary distance × volatility. Aim to make every leak, cache, mutator, and special path **explicit and justified** rather than accidental.

---

## Boundary-specific diagnostic checks

Apply these targeted probes when reviewing specialized surfaces—each emerged from repeated cross-language and multi-crate design reviews:

- **Trait & extension author privilege:** Ask whether an out-of-tree implementor can write the library's own standard or built-in implementation of a public trait using only public APIs. Check for internal-only helper hooks, private-in-public unnameable types returned by public methods, and inherent-method shadowing when standard traits are added.
- **Cross-language FFI & wrapper seams:** Look for panic-unwinding adapters (`catch_unwind`/`resume_unwind`), sentinel error wrappers, or cross-handle concurrency locks compensating for an infallible or stateful lower boundary; check parity between static type stubs/overloads and runtime dispatch, and flag raw-bytes or raw-pointer signatures that push ABI, alignment, or lifetime safety onto callers.
- **Macros, code generators, and layered pipelines:** Hold caller intent fixed while varying a single option (projection, hygiene, generated initializer placement, error recovery). In layered compilers or pipelines, verify separately that an expression can be built, matched/transformed, selected, and executed, and track each identifier's role across every stage so renaming or lowering does not conflate distinct entities.
- **Shared IRs & multi-repository boundaries:** When an intermediate layer serves multiple frontends, trace *every* frontend before calling a contract redundant (a detail unnecessary for one client may carry an invariant for another). Separate upstream contract changes from downstream wrapper cleanups, and distinguish zero callers inside a workspace from SemVer constraints on published libraries.
- **Promise-vs-implementation drift:** Compare documentation examples, docstrings, and accepted constructor flags against live code—verify that checked examples match their prose explanation and that accepted options do not silently ignore inputs or route to unimplemented stubs.
