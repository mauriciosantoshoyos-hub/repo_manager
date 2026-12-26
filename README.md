# Repo Manager

Finds the git repos in a folder (up to three levels down), shows how each one stands, and
syncs them all with one button.

## Run

```
guile start.scm ~/projects
```

This gets the latest version and starts it, with Guix supplying what it needs. Leave the folder
out to reopen the last one. To install it instead: `guix package -f guix.scm`. Without Guix:
`pip install PySide6`, then `python -m repo_manager ~/projects`. It needs git 2.40 or newer.

## What Sync does

For every ticked repo, on the branch picked in its dropdown:

1. A repo with unsaved or untracked files is skipped.
2. The ticked remotes are pulled and merged. In a conflict, the whole file from the side you
   picked (Local or Remote) is kept, and the file is listed in the report. When two remotes
   disagree, priority A wins.
3. The branch is pushed to every ticked remote. It never force-pushes.

If a merge can't be settled, nothing in that repo changes.

**Undo:** each sync that changes a branch first saves a restore point, shown in the report.
With that branch checked out, `git reset --hard <restore point>` puts your copy back. It
doesn't undo what was already pushed.

## Files

- Choices: `~/.config/repo-manager/settings.json`
- Logs: `~/.local/state/repo-manager/`

## Font

The text is set in Figtree, included under the SIL Open Font License
(`repo_manager/fonts/OFL.txt`).

## Test

```
pip install -e '.[dev]'
QT_QPA_PLATFORM=offscreen pytest && mypy && ruff check .
```
