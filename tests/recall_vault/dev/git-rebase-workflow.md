# Git Rebase Workflow

Keep feature branches current with `git fetch` then `git rebase origin/main` instead of merging main in, so history stays linear.

During a conflict: fix the file, `git add` it, `git rebase --continue`. If it goes wrong, `git rebase --abort` returns everything to how it was. `git reflog` finds the old branch tip if something is lost after the fact.

After rebasing a branch that is already pushed, push with `--force-with-lease`, never plain `--force`, so someone else's new commits are not overwritten. Do not rebase shared branches.
