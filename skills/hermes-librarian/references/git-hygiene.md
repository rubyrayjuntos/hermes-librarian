# Git hygiene — trunk-based (from CONTRIBUTING.md, .cursor/rules/git-trunk-hygiene.mdc)

`main` is the only durable branch. Every other branch is throwaway — one per PR, named `<type>/<issue>-<slug>` — and is purged automatically when its PR merges (branch-cleanup workflow plus GitHub auto-delete). `wip/<card>` is exempt from the weekly sweep while unmerged, and purged on merge like any other throwaway. Unique unmerged work gets a PR or an issue before anyone deletes its branch; stale unmerged branches are report-only, never auto-deleted.

Before/after:

```bash
git fetch --prune && git status && git worktree list && git branch -vv
git config --global fetch.prune true && git config --global pull.rebase true
```

Maintainers: `git checkout main && git pull origin main` → `git branch -d wip/x` → `git push origin --delete wip/x` → `git fetch --prune`.

Forks: once `gh repo fork; git remote add upstream ...`; every time `git fetch --all --prune && git checkout main && git pull upstream main && git push origin main`; stale? `gh repo sync` or `git reset --hard upstream/main`.

Never push `stash/local-sync/snapshot` branches.
