# Principles

The current Castellan sprint scope is [#310](https://github.com/rubyrayjuntos/hermes-librarian/issues/310): architectural independence without functionality reduction. These principles remain unchanged; the [sprint contract](docs/reports/Castellan-MVP-Sprint-Contract-Reconciliation.md) translates them into preservation and verification obligations, not a new vision or KPI claim.

The Hermes Librarian is a local-first, modular memory platform. The core stays small. These seven principles are the philosophy a module is expected to keep.

## 1. Intelligence should be accessible

A person should be able to run useful memory on a machine they already have. The core path does not require a data center, a hosted model, or a high-end GPU. Modest hardware is part of the product.

## 2. Computation should be purposeful

This is computational proportionality: use no more general-purpose LLM than the task needs, and no less than it deserves.

A general-purpose LLM is the right tool for complex interpretation and for synthesis that is genuinely ambiguous. It is the wrong default for a count, a date difference, or an exact name.

| Operation | Approach |
|---|---|
| Counts and sums | SQL aggregation |
| Dates and durations | Deterministic code |
| Exact terms | Lexical search |
| Similarity | Embeddings |
| Relationships | Graph algorithms |
| Question type | Rules, or a small classifier |
| Relevance | A lightweight reranker |
| Complex interpretation and ambiguous synthesis | The LLM |

Some of these approaches are already how the core behaves. Some are planned modules. The [roadmap](ROADMAP.md) says which. This table is not a benchmark. Speed, cost, and accuracy for each row are not measured yet, unless a file under [docs/evals/](docs/evals/README.md) says otherwise.

## 3. Memory belongs to its owner

The person whose machine holds the memory decides what is stored, what is deleted, and what may leave. One owner's delete does not remove another owner's rows.

## 4. Intelligence should be inspectable

A person can see what was stored, which module wrote it, and why a recall returned it. A derived memory points at the evidence it came from.

## 5. Complexity should be optional, with graceful degradation

The core works with every optional module off. A module turns on by itself and turns off without taking the core down. If a module cannot run — no GPU, no network, not installed — the core still answers. The answer may be less capable. It is still an answer.

## 6. Claims need evidence

A claim about accuracy, speed, cost, or hardware is measured, reproducible, and paired with its tradeoff. A number without a source file is not a result. Where there is no measurement, write **not measured yet**.

## 7. The community has a voice

Design talk happens in [GitHub Discussions](https://github.com/rubyrayjuntos/hermes-librarian/discussions). Bugs and tasks happen in [issues](https://github.com/rubyrayjuntos/hermes-librarian/issues). That is the whole channel for now. RFCs come later, once there are contributors. Project boards track delivery; they do not override the vision, roadmap or release criteria.

## Applying the principles across integrations

Review guidance for the [independent memory core](docs/decisions/ADR-001-independent-memory-core.md). These are review questions for new work. See the [vision](VISION.md) for the intended user experience.

| Principle | What evidence should a contributor supply? |
|---|---|
| Accessibility | A clean local run with prerequisites and resource requirements listed. |
| Purposeful computation | A comparison with the simplest viable method. Count generative requests separately from embedding inference. |
| Ownership | Show what a second caller can access by default, how sharing is authorized and which effects survive deletion. |
| Inspectability | Trace one delivered passage to its source. Distinguish a recorded assertion from an inference and flag missing support. |
| Optional complexity | Run the same example with the optional dependency disabled or unavailable. |
| Evidence | Preserve the source revision and original requirement alongside the interpretation. Check that the cited evidence supports the conclusion. |
| Community voice | Provide a reproducible case and explain what result would change the decision. |

Use the questions relevant to the change. A documentation correction can be checked against its source. A new retrieval default warrants paired evaluation.
