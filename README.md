# Repo Manager

[![Buy Me a Coffee](https://img.shields.io/badge/Buy_Me_a_Coffee-support-FFDD00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/mauriciosarr)

Finds the git repos in a folder (up to three levels down), shows how each one stands, and
syncs them all with one button.

![The Repo Manager window, listing four repos with their lights, remotes and Sync buttons](docs/screenshot.png)

## Start it with `start.scm`

`start.scm` is the start script. It updates Repo Manager, builds it with Guix, and opens it. The
first build takes a while; later starts are quick. If the build fails, it runs the app straight
from its files instead.

First time, download the project:

```
git clone https://github.com/mauriciosantoshoyos-hub/repo_manager.git ~/src/repo_manager
```

Then start it, with your own folder in place of `~/projects`:

```
guile ~/src/repo_manager/start.scm ~/projects
```

Leave the folder out to reopen the last one. If `guile` isn't found, put `guix shell guile --`
in front of the command.

### Other ways

- Install it as a Guix package: `guix package -f guix.scm`, then run `repo-manager`.
- Without Guix: `pip install PySide6`, then `python -m repo_manager ~/projects`. This needs
  git 2.40 or newer.

## Help

The app's **Help** tab (F1) explains every part of the window, how to fix problems it can't fix by
itself, and the basics of git. Its text is in `repo_manager/help/`.

## What Sync does

The large Sync button works on every ticked repo. The small one beside a repo syncs only that
repo, ticked or not. For each, on the branch picked in its dropdown:

1. Modified and new files are committed, if they're ticked under "Sync commits" (both are at first). If
   not, a repo that has them is skipped. Files that look private, are over 100 MB, or are repos
   themselves are never committed for you.
2. The ticked remotes are pulled and merged. In a conflict, the whole file from the side you
   picked (Local or Remote) is kept, and the file is listed in the report. When two remotes
   disagree, priority A wins.
3. The branch is pushed to every ticked remote. It never force-pushes.

If a merge can't be settled, nothing in that repo changes.

**Undo:** each sync that changes a branch first saves a restore point, shown in the report.
With that branch checked out, `git reset --hard <restore point>` puts your copy back. It
doesn't undo what was already pushed.

## The small icons

Before a repo's name is each of its remotes, in alphabetical order, with an icon: a globe for public, a padlock
for private, a folder for one on this computer, and a question mark when the app can't tell. Faded
ones are left out of Sync. Point at an icon to see which remote it is. "Public" means the server
lets anyone read the repo without logging in. The app asks each server that, and never sends your
login.

On a collapsed repo, the icon before the status says whose files win a conflict: a computer for
Local, a cloud for Remote.

Each remote shows its kind of server: GH GitHub, GT Gitea, FJ Forgejo, GL GitLab, BB Bitbucket, or
a plain server or folder. To use pictures of your own, save them in
`~/.config/repo-manager/icons/` as `github.png`, `gitea.png` and so on.

## Status, Log and notes

**Status** and **Log** beside each repo show its changed files and its commits, with what changed in
each. A note beside a repo's name is for you: it stays in the settings file on this computer and is
never pushed.

## Changing remotes

"Add remote" and "Edit" change the repo's own git settings right away. A login saved inside an
address shows as `•••`; leave that part alone to keep it.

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

## License

GPL-3.0-or-later. See [LICENSE](LICENSE). The Figtree font keeps its own license (`repo_manager/fonts/OFL.txt`).
