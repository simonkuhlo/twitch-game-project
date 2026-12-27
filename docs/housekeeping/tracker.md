# Checklist: tracker

Issues, goals and the [Project](../dev/workflow.md#the-project) agree with each other and with the code.

- [ ] **Open issues follow the rules** of [workflow.md](../dev/workflow.md#units-of-work). Run `uv run python .github/scripts/check_issues.py` and repair what it lists as small fixes. It only reads, and finds open issues
  - that aren't on the Project, or have no `Status`, `Horizon` or `Kind`;
  - tasks, goals and *Ready* bugs without an `Estimate`; ideas with one, and instructions with one that nobody works on;
  - bugs whose `Kind` isn't `fix` (no workflow can set it, see [bugs](../dev/workflow.md#bugs));
  - without an `area:*` or `feature:*` label (those labelled `documentation` or `housekeeping` don't need one);
  - below a closed goal, goals whose tasks are all closed, and *Ready* goals without tasks.
- [ ] **Closed tasks belong to the right goal.** Every issue closed in the period by a goal's PR is a sub-issue of that goal; standalone work has no parent. Look: `gh issue list --state closed --search "closed:>=YYYY-MM-DD" --json number,title`, and a goal's tasks with `gh api repos/simonkuhlo/twitch-game-project/issues/<goal>/sub_issues`.
- [ ] **Goals are closed when done**, with their tasks, and their body says what "done" meant. The `Done when` boxes of goals closed in the period are ticked, after checking each. Look: `gh issue list --label goal`.
- [ ] **Bugs are triaged.** A bug open for more than a month is reproduced and estimated, or has a comment saying what is missing; one that can't be reproduced any more is closed *as not planned* with a comment. The open bugs and their age go into the report. Look: `gh issue list --label bug --json number,title,createdAt`.
- [ ] **Status matches reality.** Nothing *In progress* without a branch or PR; nothing *Ready* that is blocked; `Horizon = Now` only for the current goal and its tasks.
- [ ] **Ideas and instructions move.** An idea open for months without discussion gets decided or dropped; an instruction that is *In progress* shows progress or questions in its comments.
- [ ] **Open issues are still relevant**, not already done by other work, not duplicates of each other. Close or merge them with a comment.
- [ ] **Findings get done.** Issues labelled `housekeeping` don't pile up at *Later*: with five or more open, propose a goal that groups them. Look: `gh issue list --label housekeeping`.
- [ ] **Stale PRs and branches:** no open PR forgotten, no unmerged remote branch without a PR. Merged branches are deleted by the repository setting *Automatically delete head branches*; check it is still on. Look: `gh pr list`, `git branch -r --no-merged origin/main`, `gh api repos/simonkuhlo/twitch-game-project --jq .delete_branch_on_merge`.
- [ ] **Dependabot and CI:** no Dependabot pull request older than a month (merge when green, or fix it on its branch); CI on `main` is green and the *Protect-main* ruleset still requires the jobs in `ci.yml`. Look: `gh pr list --author app/dependabot`, `gh run list --branch main --limit 5`.
- [ ] **PRs name the issue they close** (`Closes #n` in the body), so issues close by themselves and the PR shows up on them. An empty `Closes #` from the template means the issue was closed by hand: check it is.
- [ ] **Labels:** the `area:*` and `feature:*` labels fit; every goal, idea and instruction has its label; no label left that nothing uses.
