# Install and uninstall: test plan, automation and findings

This is the one place for how The Hermes Librarian's install, upgrade and uninstall
are tested before launch, what is automated, what still needs a person at a
real machine, and what the tests found. Update it when a finding is fixed or a
new one appears.

Last full run: 2026-12-15, against tag `v1.7.0` (`8061475`), Hermes Agent
`0.19.0`, Linux, Python 3.12/3.13, Docker 29.

## v1.8.0 rename to hermes-librarian

Since v1.8.0 the commands are `hermes-librarian-install`, `hermes-librarian-upgrade`
and `hermes-librarian-uninstall`. The old `hermes-memory-*` commands remain as
aliases that print a rename warning. Fresh installs use the provider id
`hermes-librarian`, the plugin directory `~/.hermes/plugins/hermes-librarian`,
the `hermes_librarian:` config block, `HERMES_LIBRARIAN_*` env names and the
record `~/.hermes/hermes-librarian-install.json`. An install from before v1.8.0
is moved to these names by `hermes-librarian-upgrade` (or by re-running the
installer), after backing up `config.yaml`. The lifecycle harness accepts both
sets of names, so the upgrade scenario can start from a pre-rename release.

## What a user runs

The supported path (README "Quick start", `skills/hermes-librarian-setup/SKILL.md`):

```bash
pip install "git+https://github.com/rubyrayjuntos/hermes-librarian@v1.7.0"
hermes-memory-install --yes
# ...
hermes-memory-uninstall --force --keep-db   # keep memories
hermes-memory-uninstall --force             # delete the database volume too
```

The installer (`src/hermes_librarian/install_cli.py`) writes `~/.hermes/.env`
and the librarian profile's `.env`, copies the plugin and setup skill into
both profiles, runs `hermes config set` and `hermes memory setup hybrid-age`,
writes a `hybrid_age:` block, starts Postgres on `127.0.0.1:5452` with Docker
Compose, applies migrations, creates `~/.hermes/hermes-memory/venv`, adds the
skill folder to `skills.external_dirs`, starts the graph API on
`127.0.0.1:7890`, warms the fastembed model, runs `hermes-memory-verify` and
restarts the Hermes gateway. It records what it owns in
`~/.hermes/hermes-memory-install.json`; the uninstaller removes only what that
record names.

## Test matrix

| # | Scenario | What must hold | How it is tested |
|---|---|---|---|
| S1 | Fresh install on a home that already has Hermes and the user's own settings | Exit 0, verify PASS, Hermes reports `hybrid-age`, ports 5452 and 7890 listen, the install record holds no password | CI `install lifecycle (fresh)` |
| S2 | `uninstall --force --keep-db` | Container gone, volume kept, both ports closed, the user's config, `.env` and native memory files as they were (only `HERMES_PG_PASSWORD` stays, by design) | CI `install lifecycle (fresh)` |
| S3 | Reinstall over the kept volume | Same as S1, and a row written before S2 is still there | CI `install lifecycle (fresh)` |
| S4 | Full `uninstall --force` | Same as S2, and the volume is gone. Nothing under `HOME` differs from before the install | CI `install lifecycle (fresh)` |
| S5 | Upgrade: install the previous release, `pip install` the new pin, `hermes-memory-install --yes` | Data kept, migrations idempotent, new build stamped, then S4 | CI `install lifecycle (upgrade)` |
| S6 | Config and `.env` ownership for any user content | Install then uninstall leaves every user key and line as it was | `tests/property/test_install_lifecycle.py` (Hypothesis) |
| S7 | First-run failure paths: offline tiktoken, install from the Release wheel | The provider still loads; the wheel installs | `tests/test_install_failure_paths.py` |
| S8 | Install fails part-way (Docker image build or front door fails), then re-run | Re-run completes and reuses what is there | Manual, done once here (see "Runs") |
| S9 | Clean machine: no Python venv, no Hermes, no Docker images cached | README steps work as written, timings recorded | **Ray's machine**, checklist below |
| S10 | Through Hermes itself: a fact said in chat is recalled after a gateway restart, and gone after full uninstall | Recall works, then stops | **Ray's machine**, checklist below (needs a chat model and API key) |
| S11 | macOS with Docker Desktop | S1 to S4 | **Ray's machine** or a helper's Mac. GitHub's macOS runners have no Docker |
| S12 | Windows / WSL2 | Not supported (`platforms: [linux, macos]` in the skill). Say so at launch | Not tested |

### Leftover checks

After both uninstall variants the harness checks, against a snapshot taken
before the install:

- every file and directory under `HOME` (caches of pip and Docker, Hermes logs
  and sessions excluded): new, removed or changed;
- `config.yaml` and `.env` files compared by key, not by bytes, so a change is
  named (`config:.hermes/config.yaml:memory.provider`), plus comment loss;
- the plugin directory, the setup skill, `skills.external_dirs`;
- Docker container `hermes-memory-postgres-installed`, volume
  `hermes-memory-installed_pgdata`, image `hermes-memory-postgres:local`;
- TCP ports 5452 and 7890 on loopback.

Any difference fails the run unless it is listed in `KNOWN_FINDINGS` in
`scripts/ci_install_lifecycle.py`. The list is strict: an entry that no longer
happens also fails the run, so fixing a finding means deleting its entry, and
the list always matches the code. The two `xfail(strict=True)` tests work the
same way.

## Automation (MVP)

| Piece | Where | Runs |
|---|---|---|
| Lifecycle harness | `scripts/ci_install_lifecycle.py` | CI job `install lifecycle (fresh)` and `(upgrade)` on pull requests, pushes to `main` and `v*` tags. The `release` job needs it |
| Ownership properties | `tests/property/test_install_lifecycle.py` | CI `property tests` |
| Failure paths | `tests/test_install_failure_paths.py` | CI unit run |

The CI job installs the commit under test with
`git+file://<checkout>@<sha>`, which gives the same `vcs_info` as the
documented `git+https://...@v1.7.0` pin. The upgrade leg starts from
`PREVIOUS_RELEASE` in `.github/workflows/ci.yml`; bump it, and
`HERMES_AGENT_SPEC`, at each release (`RELEASING.md`).

Run it yourself on a **disposable** Linux machine or VM (it uses the real
installer names and port 5452, and refuses to start if they exist):

```bash
python scripts/ci_install_lifecycle.py \
  --spec "git+https://github.com/rubyrayjuntos/hermes-librarian@v1.7.0" \
  --log-dir /tmp/lifecycle-logs --i-understand-this-uses-the-installed-ports
python scripts/ci_install_lifecycle.py --scenario upgrade \
  --previous-spec "git+https://github.com/rubyrayjuntos/hermes-librarian@v1.6.0" \
  --spec "git+https://github.com/rubyrayjuntos/hermes-librarian@v1.7.0" \
  --i-understand-this-uses-the-installed-ports
```

`--no-expect-verify` accepts a verify FAIL, for a network that cannot reach
Hugging Face. `--log-dir` keeps each step's output; it can hold the
disposable run's generated password.

Not automated, on purpose: the gateway restart and recall through Hermes
(needs a chat model and key), macOS, and anything that touches a real
`~/.hermes`.

## Findings on v1.7.0

Severity is for a public launch: **High** loses or silently changes a user's
own setup, **Medium** breaks a path some users will take, **Low** is clutter.

| ID | Severity | Finding | Evidence | Suggested fix |
|---|---|---|---|---|
| F1 | Fixed (follow-up to v1.8.0) | Uninstall sets `memory.provider` to `built-in`, not to the provider the user had before (for example `honcho` or `holographic`) | Lifecycle run; `test_uninstall_restores_the_users_memory_provider` (was xfail, now passes) | Fixed: before the first install (and before the rename migration) the installer saves each config's `memory.provider` in `hermes-librarian-plugins-before.json`; uninstall restores it when the value is still `hermes-librarian` or `hybrid-age`, removes the key if it was absent, and leaves a provider the user changed after install alone. Installs made before this fix have no recorded provider, so uninstall still sets `built-in` for them. The CI upgrade scenario starts from a v1.6.0 install, so it keeps this as a known upgrade-only finding (`LEGACY_UPGRADE_FINDINGS`); the fresh scenario no longer reports it |
| F2 | Fixed (pre-launch fixes) | Installing from the wheel attached to the GitHub Release (`pip install ./hermes_memory-1.7.0-py3-none-any.whl`) fails at the front-door step with "no installable package for the dedicated environment", after Postgres is up and Hermes config was already changed | Lifecycle run with a local wheel; `test_front_door_accepts_a_local_wheel` (xfail). `_spec_from_direct_url` accepts a `file:` URL only for a source tree | Accept a `file:` URL that points at an existing `.whl` |
| F3 | Fixed (#196) | `hermes_librarian.tokens` calls `tiktoken.get_encoding("cl100k_base")` at import. On first use that downloads from `openaipublic.blob.core.windows.net`; offline or firewalled it raises `ConnectionError` (not `ImportError`), so anything importing `tokens` fails | Reproduced here (host blocked); `test_tokens_import_survives_an_offline_tiktoken` (fixed in #196) | Catch `Exception` and fall back to the character estimate, with one warning. Optionally warm the encoding during install |
| F4 | Fixed (gate 2) | `hermes config set plugins.enabled "['hybrid-age']"` (Hermes 0.19.0) stores the **string** `"['hybrid-age']"`, replacing the user's list, so the user's other plugins are no longer enabled. Same for `plugins.disabled`. Uninstall restores neither. `hermes-memory-upgrade` does the same | Lifecycle run: `plugins.enabled: [my-plugin]` became `'[''hybrid-age'']'` and stayed after uninstall | Check whether these two calls are still needed now that `hermes memory setup hybrid-age` selects the provider. If they are, merge into the existing list by editing YAML, record what was added, and remove only that |
| F5 | Fixed (pre-launch fixes) for installs that recorded their pre-install state | Left after a full uninstall: `~/.hermes/compose/hermes-memory-installed.yml`, the whole `~/.hermes/profiles/librarian/` profile the installer created, empty `~/.hermes/hermes-memory/`, `~/.hermes/run/`, `~/.hermes/plugins/`, an empty `skills.external_dirs: []`, and the Docker image `hermes-memory-postgres:local` (about 690 MB here, plus the `apache/age` base image) | Lifecycle run, both variants | Record these in the install record and remove them; remove the image only on full uninstall, and say so |
| F6 | Fixed (pre-launch fixes) | A value the user had already set for an installer-owned key (for example `HYBRID_AGE_GRAPH=mine`) is overwritten by install and then deleted by uninstall | `test_env_users_own_value_for_an_owned_key_survives` (xfail) | Record pre-existing values of owned keys and restore them |
| F7 | Fixed (pre-launch fixes) | `config.yaml` is rewritten with `yaml.safe_dump`, so the user's comments are lost (Hermes's own `config set` does this too) | Lifecycle run | Use a round-trip YAML writer (`ruamel.yaml`, which Hermes already depends on), or accept and document |
| F8 | Fixed (v1.8.0 rename) | `hermes-memory-upgrade` is a console script in every install, but it looks for `scripts/migrate.py` beside the package and fails ("can't open file .../scripts/migrate.py"); it also targets the old `:5440` to `:5450` dev databases. The README has no upgrade section. The path that works (S5, verified 1.6.0 to 1.7.0) is `pip install` the new pin, then `hermes-memory-install --yes` | Ran it from a pip install | Make `hermes-memory-upgrade` print the working two-line upgrade, or drop it; add an "Upgrade" section to the README |
| F9 | Fixed (pre-launch fixes) for the install-time download | First-run downloads are not shown as such: fastembed's model (about 100 MB) goes to `$TMPDIR/fastembed_cache` by default, which many systems clear on reboot, so it can download again; tiktoken's encoding downloads on first import. The download also leaves `~/.cache/huggingface` after uninstall | fastembed `define_cache_dir`; run logs; CI lifecycle run | Set `FASTEMBED_CACHE_PATH` under `~/.hermes/hermes-memory/` in the installed env, and list both downloads in the README |
| F10 | Fixed (follow-up to v1.8.0) | After verify passes, the installer runs `hermes gateway restart`. On the CI runner, where no gateway was running, a Hermes gateway then wrote `gateway.pid`, `state.db`, `kanban.db`, `cron/` and more under `~/.hermes`, and those stayed after uninstall. So install can start Hermes's messaging gateway for a user who never ran one, and uninstall leaves it running | CI `install lifecycle (upgrade)` on PR 190; to confirm on a real machine (checklist step 4) | Fixed: install runs `hermes gateway status` first and restarts the gateway only when it reports running; otherwise it prints a hint to restart later. Tests: `tests/test_install_gateway_f10.py`. The CI upgrade scenario still sees gateway state files, left by the v1.6.0 install that runs first, so they stay a known upgrade-only finding; the fresh scenario no longer reports them |

What held, everywhere it was tested: container removed and ports 5452 and
7890 closed after both uninstall variants; volume kept by `--keep-db` and
removed otherwise; data survived `--keep-db` and reinstall; data survived the
1.6.0 to 1.7.0 upgrade (migrations idempotent, 0 applied); the user's other
`.env` keys, `model:` settings and native `memories/` files untouched; the
install record never held the password; a re-run after a failed install
completed; the `--keep-db` reinstall found the kept password without it being
in the environment.

Not install related: issue #125 was a DB-backed property test
(`test_passport_isolation.py`) about noun isolation between sessions; its fake
embedder lacked `embed_texts`, so no edges were written. Fixed with the
isolation matrix (`HERMES_MEMORY_SPEC.md` §11). Not on the install path.

## Runs

2026-12-15, in a cloud sandbox (Linux, Docker 29, Python 3.13, Hermes Agent
0.19.0). The sandbox cannot reach Hugging Face, tiktoken's host or the PGDG
apt mirror, so verify failed on `embed_null` and the Postgres image was built
from `pgvector/pgvector:pg17` plus `apache/age:release_PG17_1.6.0` instead of
`docker/Dockerfile`. Everything else ran for real.

- `pip install ./hermes_memory-1.7.0-py3-none-any.whl` then
  `hermes-memory-install --yes`: failed at the Docker image build (sandbox
  network), then, re-run with the image present, failed at the front door (F2).
- `pip install git+https://...@v1.7.0` then `hermes-memory-install --yes` over
  that half-finished home: completed up to verify (S8).
- `uninstall --keep-db`, reinstall, full uninstall, by hand and then with the
  harness: S2 to S4 as above, findings F1, F4, F5, F7.
- `v1.6.0` install, `pip install ...@v1.7.0`, `hermes-memory-install --yes`,
  full uninstall: S5 held.
- `hermes-memory-upgrade`: F8.
- The harness itself, both scenarios, installing this branch with
  `git+file://...@<sha>` as CI does and `--no-expect-verify`: `PASS lifecycle`
  (11 known findings, none unexpected; 0 stale).
- A `git+file://` spec pointing at a **shallow** clone made pip's filtered
  clone spawn thousands of `git fetch` processes until the machine ran out of
  memory. The harness now refuses a shallow repository, and the CI job checks
  out with `fetch-depth: 0`.

- 2026-12-15, first CI run on GitHub (PR 190, Hugging Face reachable):
  verify **PASSED** on install, on the upgrade install and in every phase.
  The full uninstall then found two leftovers the sandbox could not see:
  `~/.cache/huggingface` (F9) and the Hermes gateway's state (F10). Both are
  now known findings that only fire when verify passes, and the harness stops
  the gateway it started when it cleans up.

Still to do before launch: the checklist below.

## Checklist for Ray's machine (S9 to S11)

Use a machine or a new OS user account that has **never** had hermes-memory,
so `~/.hermes/hermes-memory-install.json`, port 5452 and the
`hermes-memory-installed_pgdata` volume do not exist. Your daily install stays
untouched if you use a separate account; Docker is shared between accounts, so
stop your own `hermes-memory-postgres-installed` container first, or use a VM.

1. Install Hermes Agent the way its docs say, set a chat model, and say
   something in a session. Note the time.
2. Copy `~/.hermes/config.yaml` and `~/.hermes/.env` somewhere safe (the
   "before").
3. Run the two README lines. Record: total time, whether verify printed PASS,
   and any warning. Expect a first-run embedder download of about 550 MB (measured on a clean Debian 13 install), plus about 1.7 MB for tiktoken's `cl100k_base` encoding.
4. `hermes memory status` shows `hybrid-age` as the provider.
   `curl -s 127.0.0.1:7890/api/health` answers. `hermes gateway status`:
   note whether a gateway is running now that was not before (F10).
5. In a new Hermes session, say a specific fact ("my test word is
   periwinkle"). Run `hermes gateway restart`. In another new session ask for
   it. It should come back (S10).
6. `hermes-memory-uninstall --force --keep-db`. Then check: `docker ps -a`
   has no `hermes-memory-postgres-installed`; `docker volume ls` still has
   `hermes-memory-installed_pgdata`; nothing listens on 5452 or 7890
   (`lsof -i :5452 -i :7890`); `diff` your saved config and `.env` against
   the current ones (expect F1, F4, F7 and `HERMES_PG_PASSWORD` until fixed).
7. Run `hermes-memory-install --yes` again and ask for the fact again: it
   should still be there.
8. `hermes-memory-uninstall --force`. Check as in step 6, but the volume must
   be gone too. `ls -a ~/.hermes` and compare with step 2 (expect F5 until
   fixed). `pip uninstall hermes-memory` removes the package itself; the
   uninstaller does not.
9. On a Mac, repeat 3 to 8 with Docker Desktop (S11).

Paste the outputs (with the password and keys removed) into a new "Runs"
entry above.

## Gate 2 clean-machine run and fixes (2026-12-15)

A clean Debian 13 box followed the README. Findings and what changed:

- The README `pip install` line failed with the PEP 668 "externally managed"
  error. The README now installs into `~/hermes-memory-cli` and says to keep
  that venv active for later `hermes-memory-*` commands.
- The Postgres image build needs apt.postgresql.org. The Dockerfile now
  installs `ca-certificates` and switches the PGDG source to HTTPS, so the
  build does not depend on plain HTTP.
- The embedder download was 548,031,463 bytes (about 550 MB) in
  `/tmp/fastembed_cache`, not about 100 MB. tiktoken downloaded
  `cl100k_base` (1,681,126 bytes, about 1.7 MB) into `/tmp/data-gym-cache`
  during the installer's verify step.
- F4: before changing them, install now saves `plugins.enabled` and
  `plugins.disabled` for the default and `librarian` configs in
  `~/.hermes/hermes-memory-plugins-before.json` (plugin names only). Both
  uninstall variants restore those lists and delete the file. Without that
  file (installed by an earlier version), uninstall removes only
  `hybrid-age` from `plugins.enabled` and `pgvector` from `plugins.disabled`,
  and if that empties `plugins.enabled` it uses `_default_plugins_installed`
  when present, otherwise drops the key. Tests:
  `tests/test_uninstall_plugins_restore.py`.
- F5, partly: a full uninstall removes
  `~/.hermes/compose/hermes-memory-installed.yml` (and `~/.hermes/compose`
  if empty). Both variants remove `~/.hermes/hermes-memory/` when it is
  empty. `--keep-db` keeps the compose file. Still left, and listed in the
  README: the Docker images, the model caches, the pip-installed CLI, the
  librarian profile, and `~/.hermes/run`.
- F7: comments in `config.yaml` are still lost. `ruamel.yaml` is not a
  dependency of this package, so this is documented in the README rather
  than changed.


## Pre-launch fixes for the remaining findings (2026-12-15)

Ray chose to fix every finding before the announcement. F1, F3, F4, F8 and
F10 were already fixed on `main`; this round fixed the rest, and the fresh
scenario's `KNOWN_FINDINGS` is now empty.

- **F2:** the front door accepts a `file:` URL that points at an existing
  `.whl`, so `pip install ./hermes_librarian-<version>-py3-none-any.whl`
  (the GitHub Release asset) works. A wheel deleted after `pip install`
  gets a message that says what to do.
- **F5, F6:** before its first change, the installer writes
  `~/.hermes/hermes-librarian-preinstall.json` (mode 0600,
  `src/hermes_librarian/preinstall.py`): the user's own values for keys the
  installer owns, which of `plugins`, `run`, `profiles` and
  `profiles/librarian` existed, and whether `hermes-memory-postgres:local`
  was already built. It is written only when no earlier install exists, so an
  upgrade never records the installer's own state as the user's. Uninstall
  puts the user's values back, removes the folders the install created when
  they are empty, removes the librarian profile on a full uninstall unless it
  holds sessions or other files of the user's, and on a full uninstall
  removes the image only if the install built it (a development stack's image
  stays). `--keep-db` keeps the record, the image and the librarian profile
  (its `.env` holds the kept database's password).
- **F7:** the installer no longer runs `hermes config set` for
  `plugins.enabled` and `plugins.disabled`. Hermes 0.19 treats a plugin that
  registers a memory provider as kind `exclusive` and loads it through
  `memory.provider`, so those lists never mattered for this plugin, and the
  command rewrote `config.yaml` without its comments. Hermes's own
  `memory setup` also rewrites the file from its template; the installer now
  keeps the user's text and applies only what changed
  (`yaml_text.reapply_onto`, property-tested). `top_level_block` now treats
  a column-0 `- item` as part of the key above it, which PyYAML writes by
  default.
- **F9:** the model goes to `~/.hermes/hermes-librarian/models`
  (`embed.model_cache_dir()`, `FASTEMBED_CACHE_PATH` still wins), shared by
  every profile and removed by uninstall. The installer points `HF_HOME` there
  for itself and the processes it starts, unless the user set `HF_HOME`. If
  the install-time download fails and the first recall downloads the model
  inside Hermes, Hugging Face's own files can still land in
  `~/.cache/huggingface`.

Runs in the sandbox (no Hugging Face, so `--no-expect-verify`): fresh
`PASS lifecycle` with no known findings; upgrade from `v1.6.0`
`PASS lifecycle` with only the legacy upgrade findings (an install made before
the pre-install records existed cannot be fully undone). CI with verify
required is the final check.

Not changed: an install made by v1.8.0 or earlier has no pre-install record,
so uninstalling it leaves the folders and image as before. `PREVIOUS_RELEASE`
in CI is still `v1.6.0`.
