# Launch posts

One Markdown file per channel. The workflow `.github/workflows/launch.yml`
runs `scripts/launch/launch_post.py`, which reads every `*.md` here except
this README.

## File format

```markdown
---
channel: bluesky          # discussion | awesome | marketplace | bluesky | mastodon | x | showhn | discord | reddit
wave: 1                   # 1 = on the v1.8.0 release, 2 = Thu 2027-01-07 ~14:00 UTC
scheduled_utc: 2026-12-17T14:00:00Z   # informational; the trigger decides when a wave runs
enabled: false            # only enabled: true files are validated and posted
title: "..."              # required for discussion, awesome, marketplace, showhn
category: Announcements   # discussion only (default Announcements)
target_repo: owner/repo   # awesome / marketplace (defaults: 0xNyk/awesome-hermes-agent, NousResearch/hermes-agent)
submit_url: https://...   # manual channels: where to paste it
---
First post of a thread

<!-- post -->

Second post of the thread (reply to the first)
```

A thread is several posts separated by a line containing only `<!-- post -->`.

The marketplace file adds the catalog entry after the PR body:

```markdown
PR description

<!-- file plugin-catalog/hermes-librarian.yaml -->
name: hermes-librarian
...
```

## Placeholders

`{REPO_URL}`, `{RELEASE_TAG}` and `{RELEASE_SHA}` are filled in at run time
(`LAUNCH_REPO_URL` repository variable, the release tag, and the release
commit). Any other `{UPPER_NAME}` can be supplied with a repository variable
named `LAUNCH_VAR_UPPER_NAME`. A placeholder left unfilled fails the run
before anything is posted.

## Checks before posting

All enabled posts of the wave are checked first, and any failure stops the
run before anything is posted:

- length: X 280 (URLs count as 23), Bluesky 300 graphemes, Mastodon 500 (URLs count as 23)
- never-say terms: official (except unofficial), Hermes Memory as a name,
  cheaper than, times cheaper, beats, ahead of, state of the art, close to
  Mastra, accuracy_not_capped, 0.758, 0.825, fully offline, air-gapped,
  telemetry, knowledge graph powers recall
- leftover `{PLACEHOLDER}`s

## Safety

Dry run is the default. A live post needs the repository variable
`LAUNCH_LIVE=true`, and for a manual run also `dry_run=false`. Each posted
part is recorded as a comment on the "Launch posting state" issue, so a
re-run skips it.

The files committed here are disabled placeholder examples. The real copy is
merged on launch morning.
