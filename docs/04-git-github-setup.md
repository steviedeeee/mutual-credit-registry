# Setting up Git and GitHub for this project

**Your system:** Zorin OS 18.1 (Ubuntu 24.04 "noble" base), amd64.
**Already present:** `ssh`, `ssh-keygen`, `ssh-agent`.
**Missing:** `git`, `gh` (GitHub CLI), `~/.gitconfig`, SSH keys.
**Available in apt:** `git` 2.43.0, `gh` 2.45.0.

---

## Step 1 — Install

```bash
sudo apt update
sudo apt install -y git gh
```

Check it worked:

```bash
git --version    # git version 2.43.0
gh --version     # gh version 2.45.0
```

## Step 2 — Set your identity

This is the name and email stamped on every commit. Use the same email as your
GitHub account, otherwise GitHub won't link the commits to your profile.

```bash
git config --global user.name  "Your Name"
git config --global user.email "your-github-email@example.com"
git config --global init.defaultBranch main
git config --global core.autocrlf input
```

> If you use a private/noreply email on GitHub, use that one here — GitHub
> still links the commits correctly.

Verify:

```bash
git config --global --list
```

## Step 3 — Authenticate with GitHub

**Recommended — the GitHub CLI does the SSH key dance for you:**

```bash
gh auth login
```

Choose these answers:

| Prompt | Answer |
|---|---|
| Where should your GitHub credentials be stored? | `~/.config/gh/credentials.yml` |
| What account should this machine use? | your GitHub account |
| What protocol should Git use for HTTPS connections? | `SSH` |
| Authenticate Git with your GitHub credentials? | `Y` |
| Upload your SSH key to your GitHub account? | `Y` |
| Title for the key | `mlets-zorin` (or anything) |
| Where should we save the key? | `~/.ssh/id_ed25519` |

`gh` generates the key, uploads it to your GitHub account, and writes the
`~/.ssh/config` entry for you. Verify:

```bash
gh auth status
ssh -T git@github.com
```

You should see `Hi <your-username>! You've successfully authenticated...`.

### Fallback — do it by hand

If you'd rather not use the CLI:

```bash
ssh-keygen -t ed25519 -C "your-github-email@example.com" -f ~/.ssh/id_ed25519
cat ~/.ssh/id_ed25519.pub
```

Copy that output, then in GitHub: **Settings → SSH and GPG keys → New SSH key**,
paste it, save.

```bash
cat >> ~/.ssh/config <<'EOF'

Host github.com
    HostName github.com
    User git
    IdentityFile ~/.ssh/id_ed25519
    AddKeysToAgent yes
EOF
```

### Fallback — HTTPS with a token instead of SSH

If your network blocks SSH on port 22, use a Personal Access Token
(**GitHub → Settings → Developer settings → Personal access tokens → Fine-grained**,
grant `repo` scope) and a credential helper:

```bash
git config --global credential.helper 'cache --timeout=28800'
```

Then `git push` will prompt for username and token.

---

## Step 4 — Turn this project into a repository

```bash
cd "/home/stephen/Documents/Default Project"

git init -b main
git add -A
git commit -m "Ledger core: Postgres schema with enforced double entry, domain rules, 65 tests"

# Freeze this version as a named marker
git tag v0.1-ledger-core
```

The `.gitignore` is already correct — `.venv/`, caches and `__pycache__` are
excluded. `uv.lock` **is** committed, which is what you want: it pins the exact
dependency versions.

Check:

```bash
git status          # should say "working tree clean"
git log --oneline   # one commit
git tag             # v0.1-ledger-core
```

## Step 5 — Publish to GitHub (private)

```bash
gh repo create mlets --private --source=. --remote=origin --push
```

> **`--private` matters.** This repository contains the recovered legacy schema
> and the community-currency domain model. Don't make it public by accident.

Verify:

```bash
git remote -v
gh repo view --web    # opens it in your browser
```

---

## Step 6 — Daily use

```bash
git status                    # what's changed
git diff                      # see the actual changes
git add -A && git commit -m "Add period-end charge run"
git log --oneline --graph --all
```

### Getting back to the frozen version

```bash
git checkout v0.1-ledger-core     # detached HEAD: you're now in the old version
git switch main                    # come back
```

Or, without leaving `main`, just look at the old code:

```bash
git show v0.1-ledger-core:db/schema.sql
```

### Undoing uncommitted changes

```bash
git restore .                 # discard all uncommitted edits
git restore src/mlets/domain/ # discard edits in one directory
```

### Branching for new work

```bash
git switch -c feature/charge-run
# ... work ...
git switch main
git merge feature/charge-run
```

### Tagging a new release

```bash
git tag -a v0.2-ledger-core -m "Adds the period-end charge run"
```

---

## Two side benefits

1. **OpenCode's `/undo` will now restore files.** It can't before — the docs
   are explicit that filesystem snapshots require a Git repository. Right now
   `/undo` would roll back the conversation but leave your files alone.

2. **Worktrees become available.** Once this is a repo, I can create a separate
   checkout (via `tools.opencode.worktree_create`) and do substantial work in
   it without any risk to `main`. That's the proper version of "put the update
   in a new folder" — a separate directory that shares the history, rather than
   an unrelated copy.

---

## If something goes wrong

```bash
git reflog                  # history of where HEAD has been
git reset --hard <commit>   # hard-reset to any commit (destroys uncommitted work)
git fsck                    # check repository integrity
```

To undo a commit that was already pushed:

```bash
git revert <commit-hash>    # makes a new commit undoing the old one
```

> Note that `git reset --hard` and `git revert` behave differently for *pushed*
> history. If you've already pushed to GitHub, use `revert` — never rewrite
> pushed history on a shared repository.
