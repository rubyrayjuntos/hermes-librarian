# Pull request types and validation

**Proposed policy · 16 December 2026; classifier reporting in shadow mode since 22 December 2026** · [Governance](../../GOVERNANCE.md)

The `governance: PR classifier` job in [CI](../../.github/workflows/ci.yml) now reports a classification for every pull request (changed-file routing per the rules below, written to the job summary) so the required status context is produced. This is shadow-mode reporting only: the full CI suite still runs unconditionally on every PR, no existing check is made conditional on the classification, and enforcement of the routing obligations below remains proposed policy until a maintainer approves it.

Use two decisions. The author describes the purpose of the change. The changed files and affected guarantees determine the checks. A label or checkbox cannot disable verification.

## What runs today

[CI](../../.github/workflows/ci.yml) listens for pull requests without a path filter. [PR #216's run](https://github.com/rubyrayjuntos/hermes-librarian/actions/runs/49916800390) completed nine jobs for documentation and templates, including both installation scenarios. The nightly model job, tag check and publication were skipped. The [manual pre-tag check](../../.github/workflows/release.yml) is separate. A passing PR does not establish tag readiness.

[Automated review](../../.github/workflows/opencode-pr-review.yml) and [review follow-up](../../.github/workflows/pr-review-autofix.yml) have their own triggers and permissions. Their results are separate from deterministic CI. The [branch protection configuration](../../scripts/branch_protection.json) lists two property checks and integration. Verify the live rules before making any of these conditional.

## Proposed classification

Select every applicable type. A change can add multiple obligations. The proposed checks below have no effect on current workflows.

| Type | Example | Evidence to require |
|---|---|---|
| Editorial | Spelling, navigation, prose-only examples | Links, anchors, Markdown structure and referenced claims. Limit the lightweight route to reviewed prose paths. |
| Governance | Vision, ADRs, acceptance criteria, issue templates | Editorial checks plus template metadata, cross-document consistency and maintainer review of changed commitments. |
| Contract | Public API, adapter schemas, compatibility fixtures | Validate examples and negative cases, compare the prior version, review migration and compatibility. Executable helpers add full CI. |
| Runtime | Fixes, features, refactors, tests and dependency changes | Full PR suite and focused regression cases. Changed defaults also require paired evidence. |
| Integrity | Ownership, persistence, erasure, migrations, evidence capture | Full suite plus independent negative tests, restart or recovery checks, rollback and human review. |
| Evaluation | Benchmark harness, data, scoring or artifacts | Validate schemas, fixture provenance and reproduction. Run full CI for executable changes. Require matched comparisons for claims. |
| Delivery | Packaging, versions, install scripts, release notes and workflows | Full suite, lifecycle evidence and relevant release checks. Check workflow permissions and fork boundaries for automation changes. |

**Full PR suite** means lint, both property jobs, integration, wheel, fresh schema, static release gate and fresh/upgrade lifecycle. Preserve existing dependencies. Paid model evaluations require separate authorization. Tag creation and publication never follow from PR classification.

## Proposed verification flow

The author describes intent. The classifier inspects the complete diff and combines all applicable checks. The four paths below are cumulative. Unknown changes require full verification. If the classifier cannot establish coverage, the gate blocks the change.

```mermaid
flowchart TD
    A[Pull request] --> B[Author classification]
    A --> C[Automated change inspection]
    B --> D[Determine verification requirements]
    C --> D
    D --> E[Lightweight checks]
    D --> F[Contract validation]
    D --> G[Full engineering CI]
    D --> H[Additional integrity checks]
    E --> I[Required verification result]
    F --> I
    G --> I
    H --> I
    I -->|All required checks pass| J[Maintainer review]
    I -->|Failed or missing checks| K[Block and investigate]
```

For example, [PR #217](https://github.com/rubyrayjuntos/hermes-librarian/pull/217) includes an executable validator under `docs/`. It would receive contract validation and full CI even though the files share a documentation directory.

## Routing rules for a future implementation

1. Always run a lightweight classifier and a final required result. Inspect the full base-to-head change list, including both sides of renames and deleted paths. Recompute after each update. Do not execute PR code in a privileged classifier.
2. Accumulate all obligations. Unknown paths, incomplete diffs, classifier failures and ambiguous combinations require full checks or a blocking result. A test or executable under docs cannot use a prose shortcut.
3. Report each included and omitted check with the matching reason. A required job that failed, was cancelled or unexpectedly skipped blocks success. An intentional omission needs an explicit allowlist match.
4. Keep human decisions separate. CI can verify a source link exists. A reviewer must check whether the source supports the claim. Use [paired stewardship evidence](../evals/guardian-baselines.md) when behavior changes.
5. Keep automated PR review, privileged follow-up, model spending and issue prioritization outside this change. Preserve existing fork protections and secret boundaries.

## Acceptance fixtures

| Change | Expected decision |
|---|---|
| Allowlisted guide typo only | Editorial |
| Feature template plus governance guide | Governance |
| JSON contract with examples only | Contract |
| HM-00B including validate.py | Contract plus full suite |
| README install pin plus changelog | Delivery plus full suite |
| Owner filter plus benchmark | Integrity, runtime and evaluation plus full suite |
| Rename a migration into docs | Integrity plus full suite |
| Workflow or routing policy code | Delivery plus full suite and maintainer review |
| Truncated diff or unknown path | Full suite or block |

## Rollout and rollback

First record proposed classifications in shadow mode alongside unchanged CI. Compare expected and actual routing on the fixtures and representative historical PRs. Require zero missed mandatory checks. Measure runner minutes and time to feedback before claiming savings.

Before enforcement, inventory live required contexts, test a fork and a same-repository branch, and prove the final gate blocks a missing required job. Keep existing required contexts reporting until a maintainer approves any migration. Retain full coverage on main and release tags. If checks disappear or a risky change is under-classified, restore the unconditional suite and reconcile protection settings before allowing merges.
