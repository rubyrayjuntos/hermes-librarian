---
name: "🐛 Bug Report"
about: Something in the memory pipeline misbehaved.
title: '[BUG]: '
labels: 'bug, triage'
---
## What happened?

Describe what you expected and what you observed. For suspected security issues use SECURITY.md privately.

## Reproduction

Give minimal steps with fictional data. Include the version, installation method, integration, relevant settings and whether the behavior survives a restart.

## Where did it fail?

If known, identify capture, storage, extraction, retrieval, context packing, host interpretation, correction, deletion or migration. Unknown is fine.

## Requirement, KPI and release impact

Which accepted requirement sets the expectation — spec section, ADR or
release-criteria row ID? Which KPI (K1–K10) and release row does this affect?
If no requirement covers it, say so: triage will classify it as a missing
requirement and record a decision before implementation. Unknown is fine;
maintainers help with the mapping.

## Impact and evidence

What should have been retained, shown or withheld? Include sanitized results only. Remove credentials, private conversation content, owner identifiers and connection strings.
