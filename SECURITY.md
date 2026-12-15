# Security Policy

## Supported versions

This project is stable for a **single local operator** from v1.0.0 on. Only the
latest tagged release (see [Releases](https://github.com/rubyrayjuntos/hermes-librarian/releases)
and [`CHANGELOG.md`](CHANGELOG.md)) and the latest commit on `main` are supported. Earlier version
tags are not supported unless a release announcement says otherwise.
In particular, `v0.9.0` was an install-testing pre-release and is not a public
supported release.

## Reporting a vulnerability

Do **not** open a public GitHub issue for security reports.

- Prefer [GitHub private vulnerability reporting](https://github.com/rubyrayjuntos/hermes-librarian/security/advisories/new) (enabled for this repository)
- Or email **rswan@rswan.org** (same contact as the Code of Conduct)

Include: affected version or commit, what you did, and what you observed. We will acknowledge reports and coordinate a fix before any public disclosure.

## What this software assumes

Postgres and the viz API bind **loopback only** (`127.0.0.1`). They are not a public multi-tenant service. Treat the machine as the trust boundary: anyone who can open `http://127.0.0.1:7890` or connect to `127.0.0.1:5450` can read memory data.

Do not put real secrets in issues, PRs, or `config.yaml`. DSNs and embed keys belong in environment variables (see `.env.example`).

## Git history

Some old commits contain data that was later removed from the current tree:
a persona email address, job-search notes and home network details. They also
contain an old Telegram bot token in `docs/evals/t84_raw_model_transcripts.json`
and `docs/evals/t84b_raw_model_transcripts.json`. That token belonged to a
decommissioned bot and no longer works; GitHub secret scanning flagged it, and
the alert is closed as revoked. Git history is not being rewritten, by choice.
No credential in that history is known to work.

If someone asks about it, this is the reply:

> Early eval files held some of my own data, including a token for a bot that
> has since been decommissioned. They're removed from the current tree;
> history is unchanged by choice; no credential in them is known to work.
