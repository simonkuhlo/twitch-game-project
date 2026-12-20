# Checklist: tracker

Issues, milestones and the [Project](../dev/workflow.md#the-project) agree with each other and with the code.

- [ ] **Closed issues have the right milestone.** Every issue closed in the period by a milestone PR carries that milestone; backlog work carries none. Look: `gh issue list --state closed --search "closed:>=YYYY-MM-DD" --json number,title,milestone`.
- [ ] **Milestones are closed when done**, and their description says what "done" meant. No empty or half-finished milestone left open without a reason.
- [ ] **Every open issue is on the Project** with `Status`, `Horizon` and `Kind` set. Look: `gh project item-list 7 --owner simonkuhlo --format json`.
- [ ] **Status matches reality.** Nothing *In progress* without a branch or PR; nothing *Ready* that is blocked; `Horizon = Now` only for the current milestone.
- [ ] **Open issues are still relevant**, not already done by other work, not duplicates of each other. Close or merge them with a comment.
- [ ] **Stale branches and PRs:** merged branches deleted, no open PR forgotten. Look: `gh pr list`, `git branch -r --merged origin/main`.
- [ ] **Dependabot and CI:** no Dependabot pull request older than a month (merge when green, or fix it on its branch); CI on `main` is green and the *Protect-main* ruleset still requires the jobs in `ci.yml`. Look: `gh pr list --author app/dependabot`, `gh run list --branch main --limit 5`.
- [ ] **PRs name the issue they close** (`Closes #n` in the body), so issues close by themselves and the PR shows up on them. An empty `Closes #` from the template means the issue was closed by hand: check it is.
- [ ] **Labels:** every open issue has an `area:*` or `feature:*` label (process issues may have `documentation` or `housekeeping` instead); no label left that nothing uses.
