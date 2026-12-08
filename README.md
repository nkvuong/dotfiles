# dotfiles

Cross-OS (Linux & macOS Apple Silicon) personal shell, Git, Jujutsu, SSH, tmux, direnv, and editor dotfiles managed by a zero-dependency Python 3 atomic sync engine (`dotsync.py`).

> **Disclaimer:** This is a personal open-source project created and maintained in an individual capacity. It is not affiliated with, sponsored by, or endorsed by any current or former employer.

## Highlights

- **Zero-dependency atomic sync (`dotsync.py`)**: Uses only the Python 3.9+ standard library (`mkstemp` + `fchmod` + `fsync` + `os.replace`) with:
  - Exclusive `fcntl.flock` locking on `~/.local/state/dotfiles/sync.lock`
  - Pre-load & non-empty source guard before mutating `$HOME`
  - Cross-manifest collision detection across sibling `manifest-*.json` state files
  - Strict 3-way SHA-256 reconciliation (refuses to clobber local edits unless `--force`, creating timestamped backups under `~/.local/state/dotfiles/backups/`)
  - Safe orphan pruning (only removes locally unmodified files deleted upstream)
  - OS-aware path remapping (`dst_linux` / `dst_darwin`) and explicit file/directory modes (`0600` / `0700` for SSH)
- **Modular Zsh (`~/.config/zsh/conf.d/*.zsh`)**:
  - XDG base directories in `~/.zshenv`
  - Safe macOS `$PATH` ordering (`/usr/local/bin` precedes `/opt/homebrew/bin`) and Debian `fd`/`bat` alias normalization
  - Pure-Zsh `<1ms` prompt with extensible hook arrays (`PROMPT_VCS_SKIP_PREFIXES`, `PROMPT_RIGHT_FUNCS`, `GCP_ACCOUNTS`, `GCP_PROFILE_COLORS`)
  - Isolated per-folder `gcloud` + ADC workflow via `direnv` (`use gcloud_profile`, `gcp-init`, `gcp-login`, `gcp-whoami`)
- **Overlay-friendly**: Supports optional external overlays and local untracked overrides (`~/.config/zsh/conf.d/99-local.zsh`, `~/.config/git/local.gitconfig`, `~/.ssh/config.d/*.conf`) without modifying tracked files.

## Layout

```text
.
├── LICENSE
├── README.md
├── .gitignore
├── .pre-commit-config.yaml
├── .github/workflows/secret-scan.yml
├── dotsync.py
├── manifest-map.json
├── tests/
│   └── test_dotsync.py
└── common/
    ├── home/
    │   ├── zshenv               # -> ~/.zshenv
    │   ├── zshrc                # -> ~/.zshrc
    │   ├── gitconfig            # -> ~/.gitconfig
    │   ├── gitignore_global     # -> ~/.gitignore_global
    │   ├── tmux.conf            # -> ~/.tmux.conf
    │   └── ssh/config           # -> ~/.ssh/config (0600, dir 0700)
    └── config/
        ├── zsh/conf.d/
        │   ├── 10-path.zsh
        │   ├── 20-history.zsh
        │   ├── 30-completion.zsh
        │   ├── 40-prompt.zsh
        │   ├── 50-gcp-helpers.zsh
        │   └── 90-direnv.zsh
        ├── direnv/lib/gcloud.sh
        ├── jj/config.toml
        ├── uv/uv.toml
        └── vscode/settings.json # -> OS-remapped VS Code User settings.json
```

## Quick Start

Preview changes with unified diffs before applying:

```bash
python3 -B ./dotsync.py --source . --dry-run --diff
```

Apply to `$HOME`:

```bash
python3 -B ./dotsync.py --source .
```

If pre-existing files in `$HOME` differ from the repository, `dotsync.py` refuses to overwrite them and prints a unified diff. Pass `--force` to back up existing files to `~/.local/state/dotfiles/backups/<YYYYMMDD-HHMMSS>/` before replacing them atomically:

```bash
python3 -B ./dotsync.py --source . --force
```

Inspect current sync status offline:

```bash
python3 -B ./dotsync.py --source . --status
```

### `dotsync.py` CLI Options

| Flag | Description |
|---|---|
| `--source DIR` | Source dotfiles repository directory containing `manifest-map.json` (required). |
| `--home DIR` | Override target home directory (default: `~`, useful for isolated testing). |
| `--state-dir DIR` | Override state/manifest directory (default: `<home>/.local/state/dotfiles`). |
| `--os linux\|darwin` | Override target OS detection for testing OS-scoped mappings. |
| `--snapshot-cl STR` | Optional upstream snapshot revision identifier recorded in the state manifest. |
| `--dry-run` | Compute and display actions without writing files, backups, or manifests. |
| `--diff` | Display unified diffs for modified/updated files. |
| `--status` | Print offline sync status against the last recorded manifest without modifying `$HOME`. |
| `--force` | Overwrite locally modified or pre-existing untracked files after creating a timestamped backup. |

## Machine-Local Overrides

Never commit personal emails, credentials, or machine-specific settings to this repository. Instead, place them in untracked local files:

- **Git identity**: `~/.config/git/local.gitconfig` (`~/.gitconfig` sets `useConfigOnly = true` so Git requires an explicit email per machine or overlay):
  ```ini
  [user]
      email = you@example.com
  ```
- **Zsh local hooks / aliases**: `~/.config/zsh/conf.d/99-local.zsh`
- **SSH hosts**: `~/.ssh/config.d/*.conf` (`chmod 600`)

## Isolated Per-Folder GCP Profiles (`direnv`)

Initialize a project directory with an isolated `gcloud` configuration and Application Default Credentials under `~/.config/gcloud-profiles/<profile>`:

```zsh
gcp-init dev ~/Projects/my-app my-gcp-project
cd ~/Projects/my-app
gcp-login
gcp-whoami
```

## Secret Scanning & Tests

On personal machines, install local pre-commit hooks:

```bash
pre-commit install
pre-commit run --all-files
```

Run the `dotsync.py` unit test suite (zero external dependencies):

```bash
python3 -m unittest discover -s tests -v
```
