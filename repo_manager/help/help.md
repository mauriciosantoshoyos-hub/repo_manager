# How to use this app {#use}
Repo Manager finds the git repos in a folder, shows how each one stands, and syncs them.
New to git? Start with [Git 101](#git).

## Point and learn {#tour}
Point at any part of this picture to see what it does. You can also click a part, or use the arrow
keys.

[[tour]]

## First steps {#start}
1. Press **Choose folder…** and pick the folder that holds your repos. The app looks in it and up to
three levels of folders below it.
2. Look at the lights. Green needs nothing from you.
3. Tick the repos and the remotes you want to sync.
4. Press the big **Sync** button, or the small one beside a single repo.
5. Before the first sync, check **Sync commits** on each open repo. It's on, so files you haven't
committed are saved and sent too.
6. Read the report at the bottom. When something went wrong, it has a **How to fix this** link.

At first, every repo is ticked, but only its first remote is. Nothing is pushed to your other remotes
until you tick them.

## The lights {#lights}
- **Green:** saved, and the same as every ticked remote.
- **Amber:** saved on this computer, but a ticked remote has something different.
- **Red:** there are files you haven't saved to git yet, or a merge isn't finished. Sync can save the
files for you.
- **Grey:** the app can't tell, usually because a remote didn't answer.

The app checks your files again when you come back to its window. It only asks the remotes when it
opens and when you press **Refresh** (F5).

## Find and sort repos {#find}
Type in **Filter repos** (Ctrl+F) to show only the repos that match. It looks at names, folders,
remotes and their addresses, branches, statuses and notes. With several words, a repo needs all of them:

- `unsaved` shows repos with files you haven't saved.
- `github public` shows repos with a public remote and one on GitHub.
- `not synced` shows repos that differ from a ticked remote.

**While a filter is on, every button for all repos only touches the ones you see.** The big button says
**Sync shown** to remind you. Press Esc in the box to clear it.

Click a column's title to sort by it, and click again to reverse it:

- **Remotes:** by the names of the remotes.
- **Name:** from A to Z.
- **Conflicts:** Local first, then Remote.
- **Status:** red first, then amber, grey and green.

Rows only move when you sort or filter, and when a check or a sync is done.

## See what changed {#status-log}
Two buttons beside each repo's **Sync** open a window. Pick a line on the left to see what is in it on
the right: added lines are green, and removed lines are red.

- **Status:** every modified, renamed, deleted and new file, the commits each remote is missing, the ones
you don't have yet, and anything you set aside with `git stash`.
- **Log:** the newest commits on the branch, by day. A name in brackets, such as `[origin/main]`, marks
how far that remote is.

These windows only show things. They never change your repo. **Refresh** (F5) reads it again.

## Notes {#notes}
Each repo can have a note, for where you left off or what to do next. Click **Add note** beside its name,
or click a note to change it:

- **Enter** or a click somewhere else saves it. Saving an empty note removes it.
- **Shift+Enter** adds a line, for a list.
- **Esc** leaves it as it was.

A short note sits beside the repo's name. A longer one moves to its own line. **Filter repos** finds words
in notes too.

Notes stay on this computer. They aren't part of the repo and are never pushed. If you move or rename the
repo's folder, its note doesn't follow.

## What Sync does {#sync}
For each repo, on the branch picked in its dropdown:

1. Your modified and new files are committed, if they're ticked under **Sync commits**.
2. The newest version is brought in from each ticked remote and merged with yours.
3. The result is pushed to every ticked remote.

Sync never forces a push. If a merge can't be settled, or a remote's history was rewritten, nothing in
that repo changes.

## Which files Sync commits {#commits}
Each open repo has two ticks beside **Sync commits**. Both start on:

- **Modified:** files git already knows that you changed, renamed or deleted.
- **New:** files git has never saved. Files listed in `.gitignore` don't count.

The number beside each is how many there are now. The commit's message names the files, such as
`Update report.md; add chart.png`.

**If you untick one,** a repo that has files of that kind is skipped until you deal with them. That way,
half of your work is never sent without the other half.

Sync stops and asks you about some files instead of committing them: see
[Sync didn't commit a file](#held-back). It also only commits to the branch you have checked out.

## When files conflict {#conflicts}
A conflict is when you and a remote changed the same part of the same file. **On conflict keep** says
who wins:

- **Local:** your computer's version of the whole file is kept.
- **Remote:** the remote's version of the whole file is kept.

The other version of that file is dropped, even the parts that didn't conflict. The report lists every
such file, so check them. To get a dropped version back, see
[Sync kept the wrong version](#wrong-side).

With several remotes, **priority A** wins when they disagree with each other.

## Remotes {#remotes}
A remote is a copy of the repo somewhere else, such as GitHub or your own server.

- **Tick** a remote to include it in Sync.
- **Add remote** adds one to the repo right away.
- **Edit** changes a remote's name or address. A login saved in the address shows as `•••`. Leave that
part alone to keep it.

## Branches {#branches}
Each repo syncs one branch: the one in its dropdown. If that isn't the branch you have checked out,
Sync updates it without touching the files in your folder.

If the app says a branch is gone, it was deleted or renamed. Pick another one in the dropdown.

## The small icons {#icons}
Before each repo's name are its remotes, in alphabetical order:

- **Globe:** public. Anyone who can reach the server can read it.
- **Padlock:** private.
- **Folder:** a copy in a folder on this computer.
- **Question mark:** the app can't tell.

A faded one is left out of Sync. On a collapsed repo, a **computer** means Local wins conflicts, and a
**cloud** means Remote does.

## Undo a sync {#undo}
Before a sync changes your branch, it saves a restore point and shows its name in the report. To go
back, open the repo in a terminal, with that branch checked out and nothing unsaved:

```
git reset --hard refs/repo-manager/backup/2026-01-31T093000-main
```

Use the name from your own report. To list all of them:

```
git for-each-ref refs/repo-manager/backup
```

This only changes your computer. What was already pushed stays on the remotes, and the next sync
brings it back.

# Common problems this app can't fix {#problems}
Some problems need a decision that only you can make, so the app stops instead of guessing. Each fix
below is done in a terminal.

In the snippets, change these to your own: `~/projects/my-repo` is the repo's folder, `origin` is the
remote's name, and `main` is the branch.

## Unrelated histories {#unrelated}
**You see:** `refusing to merge unrelated histories`

**Why:** the two copies don't share a starting point, so git sees two different projects. Usually one
copy's history was rewritten, for example to remove private files. Or the remote was created with its
own README.

**Don't force the merge until you know why.** If the history was rewritten to remove something
private, merging puts it back.

1. Compare the two:

```
cd ~/projects/my-repo
git fetch origin
git log --oneline -5 main
git log --oneline -5 origin/main
```

2. **If the remote is right,** make a backup, then switch your computer to the remote's version. This
deletes changes that exist only on your computer, so the backup matters:

```
cp -a ~/projects/my-repo ~/my-repo-backup
git switch main
git reset --hard origin/main
```

3. **If your computer is right,** replace the remote's version. This permanently overwrites it:

```
git push --force origin main
```

4. **If you need both,** such as a new GitHub repo that only has a README, join them once:

```
git pull --no-rebase --allow-unrelated-histories origin main
```

Every other computer and remote with the old history needs step 2 or step 3 too.

## A remote's history was rewritten {#rewritten}
**You see:** `The history on github was rewritten, and this computer still has the old one`

**Why:** someone replaced the history on that remote, and commits that used to be there are gone. It's
often done to remove a private file. Syncing would put those commits back, so the app stops.

1. See which commits were removed. If you expected this, go on to step 2:

```
cd ~/projects/my-repo
git fetch origin
git log --oneline origin/main..main
```

2. **If the message says "this computer",** make a backup, then switch to the new history. This deletes
changes that exist only on your computer, so the backup matters:

```
cp -a ~/projects/my-repo ~/my-repo-backup
git switch main
git reset --hard origin/main
```

3. **If it names another remote,** do step 2 first, then replace that remote's old history. This
permanently overwrites it. Here it's called `other`:

```
git push --force other main
```

4. **If the rewrite was a mistake** and you want the old commits back, put your version on the remote.
This permanently overwrites it:

```
git push --force origin main
```

## Private files in the history {#private}
**You see:** nothing. You notice that a password, a key or a private file was committed.

**Why:** deleting the file isn't enough. Git keeps every old version.

1. **If it was a password or key, change it now.** Treat it as stolen, even if the repo is private.
2. In Repo Manager, untick this repo on every computer until you're done. **If an old copy syncs, it
can put the file back.** The app stops when it notices, but it can't always tell.
3. Copy the file somewhere safe if you still need it. Then make a fresh copy of the repo and remove the
file from all of its history:

```
git clone git@github.com:you/my-repo.git ~/my-repo-clean
cd ~/my-repo-clean
guix shell git git-filter-repo -- git filter-repo --invert-paths --path secrets.txt
```

4. Check that nothing is listed here:

```
git log --all --oneline -- secrets.txt
```

5. Send the clean history to the remote. This permanently overwrites it:

```
git remote add origin git@github.com:you/my-repo.git
git push --force --all origin
git push --force --tags origin
```

6. Replace every other copy, using [A remote's history was rewritten](#rewritten).

GitHub may still keep the old files for a while. For something serious, ask GitHub Support to remove
them.

## Sync kept the wrong version {#wrong-side}
**You see:** a file listed under "one side's version was dropped" and you wanted that side.

**Why:** Sync keeps one side's whole file, as set by **On conflict keep**. The dropped version is still
in the history.

If that sync was the last thing that happened in the repo, get one file back like this:

1. To get the **remote's** version, when Local was kept:

```
git restore --source=HEAD^2 -- path/to/file
```

2. Or to get **your** version, when Remote was kept:

```
git restore --source=HEAD^1 -- path/to/file
```

3. Check the file, then save it and sync again:

```
git commit -am "Bring back my version of the file"
```

To combine both versions, copy what you need from the dropped one into the file by hand. To undo the
whole sync, see [Undo a sync](#undo).

## Unsaved or untracked files {#unsaved}
**You see:** a red light, and `Skipped: 2 unsaved or untracked files`

**Why:** Sync only sends work that is saved to git, called a commit. It can do that for you, but not
when that kind of file is unticked, or when another branch is checked out than the one you picked.

The easiest fix is to tick **Modified** and **New** beside **Sync commits**, then sync again. To decide
file by file instead:

1. See which files they are:

```
cd ~/projects/my-repo
git status
```

2. **To save them:**

```
git add -A
git commit -m "Say what you changed"
```

3. **To set them aside** and bring them back after the sync:

```
git stash -u
git stash pop
```

4. **To make git ignore a file** that should never be saved, such as a log or a password file:

```
echo "debug.log" >> .gitignore
git add .gitignore
git commit -m "Ignore the log"
```

5. **To throw away** your changes to a file. They can't be brought back:

```
git restore path/to/file
```

## Sync didn't commit a file {#held-back}
**You see:** `looks private`, `is over 100 MB` or `is a repo inside this one`

**Why:** once a file is pushed, it's hard to take back. So Sync leaves these for you to decide, and
commits nothing in that repo until you do.

1. **If git should never save it,** such as a password file, a download or another repo, ignore it. Then
sync again:

```
cd ~/projects/my-repo
echo ".env" >> .gitignore
```

2. **If it's safe to send,** stage it yourself. Sync then commits it with the rest:

```
git add .env
```

GitHub refuses files over 100 MB, so staging one of those only helps with other servers.

## Unfinished merge or rebase {#unfinished}
**You see:** `Unfinished merge`, or the same with rebase, cherry-pick, revert or bisect. Or a file has
an `unsettled conflict`.

**Why:** someone started it in a terminal or an editor and didn't finish.

1. See what is going on:

```
git status
```

2. **To cancel it** and go back to how things were, use the one that matches:

```
git merge --abort
git rebase --abort
git cherry-pick --abort
git revert --abort
git bisect reset
```

3. **To finish a merge instead,** fix the files that `git status` lists, then:

```
git add -A
git commit
```

## A file and folder clash {#clash}
**You see:** `a file and a folder clash; merge this one by hand`

**Why:** one side has a file with a name that the other side uses for a folder. There's no way to keep
both.

Rename yours, then sync again:

```
git mv notes notes-old
git commit -m "Rename notes so it doesn't clash"
```

If `notes` is a folder on your side, the same command works.

## The wrong login, or none {#login}
**You see:** `Permission denied (publickey)`, `could not read Username` or `Authentication failed`

**Why:** the server doesn't know it's you. The app never asks for passwords. It uses the logins git
already has. An SSH key is the easiest.

1. See if you already have a key. If this shows a line starting with `ssh-`, skip to step 3:

```
cat ~/.ssh/id_ed25519.pub
```

2. Make one. Press Enter to accept the suggested file:

```
ssh-keygen -t ed25519
cat ~/.ssh/id_ed25519.pub
```

3. Copy that whole line into your account's settings. On GitHub it's **SSH and GPG keys**, and on Gitea
it's **SSH / GPG Keys**.
4. Test it. Use your own server's name for Gitea:

```
ssh -T git@github.com
```

5. In Repo Manager, press **Edit** on the remote and use the SSH form of the address:
`git@github.com:you/my-repo.git`

If your key has a passphrase, unlock it, then start Repo Manager from that same terminal:

```
eval "$(ssh-agent)"
ssh-add
```

## The server's identity isn't known {#host-key}
**You see:** `Host key verification failed`

**Why:** this computer hasn't connected to that server before, or the server's key changed.

1. Connect once by hand. Compare the fingerprint it shows with the one your server or GitHub
publishes, then type `yes`:

```
ssh -T git@your.server
```

2. If it warns that the **identification has changed**, find out why first. Go on only if you know the
server was reinstalled:

```
ssh-keygen -R your.server
```

## The remote can't be reached {#offline}
**You see:** `Can't reach it`, `Could not resolve host`, `Connection refused` or `Gave up after`

**Why:** the network or the server is down, or the address has a mistake in it.

1. Check the address with **Edit**. Look for typing mistakes.
2. See what git says:

```
cd ~/projects/my-repo
git fetch origin
```

3. For your own server, check that it's on and answers. Then press **Refresh**.

## The repo isn't found {#not-found}
**You see:** `Repository not found` or `does not appear to be a git repository`

**Why:** the repo was deleted, renamed or moved, or was never created. Servers also say this when your
account isn't allowed to see it.

1. Open the repo's page in your browser while logged in. If it's missing, create an empty one there,
with no README.
2. Press **Edit** and copy in the address from that page.
3. If the address is right, check your login: see [The wrong login, or none](#login).

## The branch is protected {#protected}
**You see:** `protected branch` or `pre-receive hook declined`

**Why:** the server has a rule about who can push to that branch, or a check that failed.

1. **To change the rule** on your own repo: open its **Settings**, then **Branches**, and edit or remove
the rule.
2. **To follow the rule instead,** push your work to a new branch and open a pull request on the server:

```
git push origin main:my-changes
```

## No permission to push {#no-rights}
**You see:** `Permission to someone/project.git denied`

**Why:** you can read this repo but not change it. This is normal for someone else's project.

Untick that remote in Repo Manager. To send changes to that project, make your own copy of it, called a
fork, on the server and add the fork as a remote.

## Password or key blocked {#push-protection}
**You see:** `push protection` or `GH013`

**Why:** GitHub found something that looks like a password or key, and blocked it.

1. **Change that password or key now** if it's real.
2. If it's only in your last commit, take it out of the file, then replace that commit:

```
git add -A
git commit --amend --no-edit
```

3. If it's in older commits, follow [Private files in the history](#private).

## A file is too big for GitHub {#too-big}
**You see:** `exceeds GitHub's file size limit of 100.00 MB` or `GH001`

**Why:** GitHub refuses files over 100 MB, even when a later commit deletes them.

1. If the file is only in your last commit, take it out of git but keep it on disk:

```
git rm --cached big-file.zip
echo "big-file.zip" >> .gitignore
git add .gitignore
git commit --amend --no-edit
```

2. If it's in older commits, follow [Private files in the history](#private) with that file's name.

## Pushed at the same moment {#rejected}
**You see:** `fetch first`, `non-fast-forward` or `The branch changed while syncing`

**Why:** the remote or your branch got something new while the sync was running.

Press **Sync** again. If it keeps happening, look for something that pushes to the repo by itself.

## "Doesn't have this branch" {#main-master}
**You see:** a remote says it doesn't have this branch, but you know it has your work.

**Why:** the branch has another name there. Older repos use `master`, and newer ones use `main`. If you
sync now, the remote ends up with both.

1. See the names on each side:

```
git branch
git ls-remote --heads origin
```

2. To rename yours to match the remote:

```
git branch -m master main
```

If the remote is simply new and empty, there's nothing to fix. Sync creates the branch.

## Git doesn't know who you are {#identity}
**You see:** `Please tell me who you are` or `empty ident name`

**Why:** every commit needs a name and email, and git doesn't have yours yet.

```
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
```

These show up in every commit, including public ones.

## A file is in the way {#overwritten}
**You see:** `would be overwritten by merge`

**Why:** the remote added a file that you also have, but yours isn't saved in git. It's usually a file
that git ignores. The app won't overwrite it.

1. Move yours out of the repo, then sync again:

```
mv settings.local ~/settings.local.mine
```

2. Compare the two, and keep what you need:

```
diff settings.local ~/settings.local.mine
```

## Another git command is busy {#lock}
**You see:** `index.lock: File exists` or `Another git process seems to be running`

**Why:** git is busy in this repo, or it crashed and left its lock behind.

1. Close other programs that use this repo, wait a moment, and try again.
2. If nothing is using it, remove the lock:

```
rm ~/projects/my-repo/.git/index.lock
```

## Folder owned by someone else {#ownership}
**You see:** `Can't read this repo`, and `detected dubious ownership`

**Why:** the files belong to a different user, often because a container or `sudo` made them. Git
refuses, to keep you safe from someone else's settings.

1. See who owns it:

```
ls -ld ~/projects/my-repo
```

2. If it's yours, take it back:

```
sudo chown -R "$USER" ~/projects/my-repo
```

3. Or keep the owner, and tell git that you trust this folder:

```
git config --global --add safe.directory ~/projects/my-repo
```

## The copy is missing old history {#shallow}
**You see:** `shallow update not allowed`, or [Unrelated histories](#unrelated) in a repo that was cloned
with `--depth`

**Why:** the repo was downloaded with only its newest commits.

```
git fetch --unshallow origin
```

## A deleted branch comes back {#deleted-branch}
**You see:** a branch you deleted on the server is there again.

**Why:** you still have it on your computer, and it's picked in the dropdown, so Sync pushed it again.

Switch to another branch, then delete the old one on both sides:

```
git switch main
git branch -d old-branch
git push origin --delete old-branch
```

If git says it isn't fully merged, it has work that exists nowhere else. Check it before you use `-D`
instead of `-d`.

## No branch is checked out {#detached}
**You see:** no branch in the dropdown says "(checked out)".

**Why:** the folder shows one old commit instead of a branch. Git calls this a detached HEAD. New
commits made here belong to no branch.

1. If you made commits you want to keep, give them a branch:

```
git switch -c my-new-branch
```

2. If you didn't, go back to your branch:

```
git switch main
```

## A repo has no commits yet {#no-commits}
**You see:** `No commits yet`

**Why:** there is nothing to sync until something is saved.

```
git add -A
git commit -m "First commit"
```

## A repo isn't in the list {#not-listed}
**Why:** the app only lists folders with their own `.git` folder inside. It doesn't list:

- repos more than three levels below the folder you picked
- repos inside another repo, such as submodules
- extra worktrees
- folders that are links to somewhere else

Pick a folder closer to the missing repo with **Choose folder…**.

# Git 101 {#git}
The ideas you need to follow what this app shows you.

## What git does {#what-git-does}
Git remembers every saved version of a project. You can go back to any of them, see what changed, and
keep copies in several places without mixing them up.

A folder that git watches is called a **repository**, or repo. All of its history is in a hidden folder
inside it, named `.git`.

## From your files to the server {#flow}
A change goes through four places:

[[flow]]

1. **Your files:** what you see and edit.
2. **Staged:** the changes you picked for the next save.
3. **Committed:** saved in the history on your computer.
4. **Remote:** a copy on a server.

Sync does the last step for you, in both directions. It can also do the first two, for the files ticked
under [Sync commits](#commits).

## The words {#words}
- **Commit:** one saved version, with a message, a date and a name.
- **Branch:** a line of commits with a name. The main one is usually `main` or `master`.
- **Remote:** another copy of the repo, usually on a server. The first is usually named `origin`.
- **Clone:** download a repo with its whole history.
- **Fetch:** ask a remote what is new, without changing your files.
- **Pull:** fetch, then merge what is new into your branch.
- **Push:** send your commits to a remote.
- **Merge:** join two lines of commits.
- **Conflict:** both sides changed the same lines, so someone has to choose.
- **HEAD:** the commit that your folder shows right now.
- **Untracked:** a file that git has never been told to save.

## The everyday routine {#routine}
1. Change some files.
2. See what changed:

```
git status
git diff
```

3. Save it, with a message that says why:

```
git add -A
git commit -m "Fix the date on the invoice"
```

4. Press **Sync**.

You can skip step 3 and let Sync commit for you, but a message of your own says why you made the change.
Small, frequent commits are easier to understand and easier to undo.

## Start a new repo {#new-repo}
1. In the project's folder:

```
cd ~/projects/new-thing
git init -b main
git add -A
git commit -m "First commit"
```

2. On GitHub or your own server, create an **empty** repo with the same name. Don't let it add a README
or a license, or you'll get [Unrelated histories](#unrelated).
3. In Repo Manager, press **Refresh**, then **Add remote** on the new repo, then **Sync**.

## Download a repo {#clone}

```
cd ~/projects
git clone git@github.com:you/my-repo.git
```

Then press **Refresh** to see it here.

## Use branches {#use-branches}
A branch lets you try something without touching the version that works.

1. Start one:

```
git switch -c try-something
```

2. Commit to it as usual. When you like it, bring it into `main`:

```
git switch main
git merge try-something
git branch -d try-something
```

3. If you don't like it, go back to `main` and delete the branch. This throws its work away:

```
git switch main
git branch -D try-something
```

## Merge conflicts {#merge-conflicts}
When you merge in a terminal and both sides changed the same lines, git marks them in the file:

```
<<<<<<< HEAD
your version
=======
their version
>>>>>>> origin/main
```

Edit the file so it reads the way you want, delete the three marker lines, then:

```
git add -A
git commit
```

Sync never leaves these marks. It keeps one side's whole file, as you chose in
[On conflict keep](#conflicts).

## Ignore files {#ignore}
List files that git should never save in a file named `.gitignore`, one per line:

```
*.log
build/
.env
```

This only works for files that git isn't already saving. For those, first run:

```
git rm --cached path/to/file
```

Put password files in it **before** your first commit. Afterwards is too late: see
[Private files in the history](#private).

## Look around {#look-around}

```
git log --oneline -10
git show HEAD
git diff
git log --oneline -- path/to/file
```

In order: the last ten commits, what the newest one changed, what you changed since then, and the
history of one file. Press `q` to leave a long list.

## Undo things {#undo-git}
- **Unstage a file,** and keep your changes:

```
git restore --staged path/to/file
```

- **Throw away changes** to a file since the last commit. They can't be brought back:

```
git restore path/to/file
```

- **Fix the last commit's message,** before you push it:

```
git commit --amend -m "A better message"
```

- **Undo a commit you already pushed,** by adding one that does the opposite:

```
git revert HEAD
```

- **Find a lost commit:** git remembers where you've been for a few weeks.

```
git reflog
```
