# Checklist: tracker

Issues, goals and the [Project](../dev/workflow.md#the-project) agree with each other and with the code.

- [ ] **Closed tasks belong to the right goal.** Every issue closed in the period by a goal's PR is a sub-issue of that goal; standalone work has no parent. Look: `gh issue list --state closed --search "closed:>=YYYY-MM-DD" --json number,title`, and a goal's tasks with `gh api repos/simonkuhlo/twitch-game-project/issues/<goal>/sub_issues`.
- [ ] **Goals are closed when done**, with their tasks, and their body says what "done" meant. No goal left open whose tasks are all closed, and no goal without tasks that is *Ready*. Look: `gh issue list --label goal`.
- [ ] **Every open issue is on the Project** with `Status`, `Horizon` and `Kind` set, and `Estimate` on every task and goal (ideas and instructions have none). Look: `gh project item-list 7 --owner simonkuhlo --format json`.
- [ ] **Status matches reality.** Nothing *In progress* without a branch or PR; nothing *Ready* that is blocked; `Horizon = Now` only for the current goal and its tasks.
- [ ] **Ideas and instructions move.** An idea open for months without discussion gets decided or dropped; an instruction that is *In progress* shows progress or questions in its comments.
- [ ] **Open issues are still relevant**, not already done by other work, not duplicates of each other. Close or merge them with a comment.
- [ ] **Stale PRs and branches:** no open PR forgotten, no unmerged remote branch without a PR. Merged branches are deleted by the repository setting *Automatically delete head branches*; check it is still on. Look: `gh pr list`, `git branch -r --no-merged origin/main`, `gh api repos/simonkuhlo/twitch-game-project --jq .delete_branch_on_merge`.
- [ ] **Dependabot and CI:** no Dependabot pull request older than a month (merge when green, or fix it on its branch); CI on `main` is green and the *Protect-main* ruleset still requires the jobs in `ci.yml`. Look: `gh pr list --author app/dependabot`, `gh run list --branch main --limit 5`.
- [ ] **PRs name the issue they close** (`Closes #n` in the body), so issues close by themselves and the PR shows up on them. An empty `Closes #` from the template means the issue was closed by hand: check it is.
- [ ] **Labels:** every open issue has an `area:*` or `feature:*` label (process issues may have `documentation` or `housekeeping` instead); every goal, idea and instruction has its label; no label left that nothing uses.
