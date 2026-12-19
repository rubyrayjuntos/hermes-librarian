## Work type
<!-- Choose one primary purpose. New behavior outside approved scope needs feature review. -->
- [ ] Feature
- [ ] Existing commitment
- [ ] Defect
- [ ] Engineering improvement

## Summary
<!-- What changes, why now, and how can it be reversed? -->

## Dependency and merge plan
- Hard prerequisites: <!-- Link issues with native "blocked by" relationships, or write "None" -->
- Base branch / merge order: <!-- main for independent work, or name the required PR branch and why -->
- Tested commit SHA: <!-- Exact commit used for evidence; update if the candidate changes -->

## Governance record
- Issue: <!-- Refs #123 or Closes #123. Stop if the issue is missing. Use Refs for partial work on a Deliverable; Closes only when this PR completes its acceptance condition. -->
- Parent Deliverable: <!-- #123 when the issue is a Task under a Deliverable, or "None" -->
- Decision: <!-- For a feature link the recorded approval, for an existing commitment cite its approved source. Otherwise explain the defect or improvement. -->
- Roadmap: <!-- Work ID or reason outside roadmap -->
- Alignment: <!-- Vision outcome → K1 etc. Required for features. Otherwise explain if unrelated. -->
- ADR: <!-- Decision and contract links if applicable, or explain why unnecessary -->

## Release criteria verdict
<!-- Approval is review against the Deliverable's release criteria issue. -->
- Criteria issue: <!-- #123 linked to the Deliverable, or "None" with reason -->
- Rows claimed Met: <!-- RELEASE_CRITERIA row IDs + evidence links, or "None" -->
- Rows explicitly not claimed: <!-- Row IDs this PR does not move -->

## Change types and risk
<!-- Select every applicable risk. See docs/ops/pr-validation.md. -->
- [ ] Editorial
- [ ] Governance
- [ ] Contract
- [ ] Runtime
- [ ] Integrity
- [ ] Evaluation
- [ ] Delivery

## Evidence
<!-- Choose one. For tracked evidence keep one row per KPI. Use accumulated, measured or achieved. Remove the table for no claim. -->
- [ ] No KPI claim
- [ ] Tracked evidence

| KPI | State | Before | After | Evidence |
|---|---|---|---|---|
| K_ | ___ | ___ | ___ | ___ |

- Method: <!-- Cases, denominator, units, exclusions and reproducible link, or scope of manual review -->
- Performance: <!-- Results and simplest comparison, or reason outside scope -->
- Stewardship: <!-- Allowed and withheld cases, losses, exposures, resource cost, or reason outside scope. No combined score. -->

## Property testing
- Invariants: <!-- Property and test paths, justified alternative or why none apply. Flag calibrated thresholds. -->

## Discoveries
- Findings: <!-- None, or issue per finding and classification. For deferrals use “deferred because …, revisit …”. -->

## Validation
- Checks: <!-- Commands, counts, skipped checks, expected failures, CI status, remaining risks and rollback -->

## Reconciliation
<!-- Before merge. Give a reference or specific reason for each omission. -->
- Tracker: <!-- Updated in diff, or existing VISION_TRACKER.md link plus “because …” -->
- Roadmap update: <!-- Change or reason -->
- Issue disposition: <!-- Review status recorded on issue or reason pending -->
- Release criteria: <!-- Affected row IDs and status, or reason none apply -->

<!-- After merge record final SHA, disposition, deferred checks and any new observations on the issue. -->
