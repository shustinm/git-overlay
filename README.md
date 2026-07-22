# git-overlay

Personal overlay manager for git worktrees. Manages a secondary git repo inside `.git/overlay/` that symlinks personal untracked files (configs, ignore files, Cursor skills) across all worktrees.

## Problem

You work in a large monorepo and want personal files (`.rgignore`, `pyrightconfig.json`, `.cursor/skills/`) that:

- Are **not tracked** by the shared repo
- Are **backed up** via git (your own private repo)
- Are **automatically available** in all worktrees
- Stay in **sync** — edit one, all worktrees see the change (symlinks)

## Install

```bash
uv tool install git-overlay
```

Or from source:

```bash
uv tool install /path/to/git-overlay
```

This puts `git-overlay` on your PATH, which git discovers as `git overlay`.

The man page for `git overlay --help` is installed automatically on first use.
To install it manually instead (e.g. system-wide):

```bash
make install-man              # → /usr/local/share/man/man1
```

## Quick Start

```bash
cd ~/work/monorepo

# Initialize the overlay repo inside .git/overlay/
git overlay init --remote git@github.com:you/monorepo-overlay.git

# Add a personal file
echo "target/\n.venv/" > .rgignore
git overlay add .rgignore

# Add a skills submodule
git overlay add-module https://github.com/you/cursor-skills \
  --map .cursor/skills:.cursor/skills/cursor-skills

# Add another path from an existing submodule (e.g. commands)
git overlay map-module cursor-files \
  --map orion/commands:.cursor/commands/private

# Check status
git overlay status
```

## How It Works

```
.git/overlay/                    ← secondary git repo (your private backup)
├── .rgignore                    ← owned files mirror the worktree layout
├── pyrightconfig.json
├── .cursor/
│   └── skills/
│       └── my-skills -> ../../submodules/my-skills/.cursor/skills  ← shim
├── submodules/
│   └── my-skills/              ← git submodule
└── .git/
    └── hooks/post-commit       ← auto-syncs on commit

worktree-1/.rgignore -> ../.git/overlay/.rgignore     ← relative symlink
worktree-2/.rgignore -> ../../repo/.git/overlay/.rgignore
```

**Owned files** live at their natural path in the overlay (mirror structure).
**Submodule content** is mapped via shim symlinks inside the overlay.
The sync algorithm walks the overlay tree uniformly — it doesn't distinguish between the two.

## Searching with `fd` and `rg`

Monorepo `.gitignore` usually ignores `.cursor/*`. Overlay skills are symlinked shims (for example `.cursor/skills/triage-master` → `.git/overlay/...`).

On each `git overlay sync`, managed **un-ignore** rules are written into overlay `.rgignore`, `.ignore`, and `.fdignore` so ripgrep and fd can see overlay paths. Symlinked directories still require following links:

```bash
rg --follow client-system-logs
fd -L client-system-logs
```

Scoped search also works without `-L` when you pass the shim path explicitly:

```bash
rg client-system-logs .cursor/skills/triage-master
fd client-system-logs .cursor/skills/triage-master
```

## Commands

| Command | Description |
|---------|-------------|
| `git overlay init [--remote URL]` | Bootstrap overlay repo, install hooks, sync existing worktrees |
| `git overlay sync [--safe\|--prompt\|--force]` | Create/update symlinks, `.git/info/exclude`, and search un-ignore rules |
| `git overlay add <file>` | Move a file from worktree into overlay, replace with symlink |
| `git overlay add-module <url> --map src:dst` | Add a git submodule with symlink mappings |
| `git overlay map-module <name> --map src:dst` | Add mappings to an existing submodule (new shims) |
| `git overlay status` | Show linked files, stale links, submodule state |

## Conflict Modes

When sync encounters an existing file at a symlink target:

- `--safe` (default) — fail loudly, don't touch anything
- `--prompt` — ask interactively what to do
- `--force` — back up existing file to `.bak` and replace with symlink

## Hooks

`git overlay init` installs two hooks:

1. **Primary repo `post-checkout`** — runs `git overlay sync` only when you create a new worktree (not on branch checkout)
2. **Overlay repo `post-commit`** — runs `git overlay sync` when you commit changes to the overlay

If a `post-checkout` hook already exists, you're prompted to either append or get a snippet to add manually.

## Publishing to PyPI

To publish `git-overlay` to PyPI so anyone can `uv tool install git-overlay` (or `pip install git-overlay`):

### 1. Add metadata to `pyproject.toml`

```toml
[project]
# ... existing fields ...
license = "MIT"
authors = [{name = "Your Name", email = "you@example.com"}]
readme = "README.md"
classifiers = [
    "Development Status :: 4 - Beta",
    "Environment :: Console",
    "Intended Audience :: Developers",
    "License :: OSI Approved :: MIT License",
    "Programming Language :: Python :: 3.14",
    "Topic :: Software Development :: Version Control :: Git",
]

[project.urls]
Repository = "https://github.com/you/git-overlay"
```

### 2. Create a PyPI account and API token

- Register at https://pypi.org/account/register/
- Create an API token at https://pypi.org/manage/account/token/ (scope it to the `git-overlay` project after first upload)

### 3. Build and publish

```bash
# Build the distribution
uv build

# Publish (first time — will prompt for token)
uv publish

# Or with token explicitly:
uv publish --token pypi-AgEIcH...
```

### 4. Subsequent releases

```bash
# Bump version in pyproject.toml, then:
uv build && uv publish
```

### Alternative: publish from a private registry

If you want to keep this on a private PyPI (e.g., your company's Artifactory or GitLab):

```bash
uv publish --publish-url https://git.example.com/api/packages/michael.shustin/pypi
```

Then install with:

```bash
uv tool install git-overlay --index-url https://git.example.com/api/packages/michael.shustin/pypi/simple
```

## Requirements

- Python 3.14+
- git
