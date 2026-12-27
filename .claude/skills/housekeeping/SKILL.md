---
name: housekeeping
description: Run a housekeeping session for this project - collect the work since the last session, check the project against the checklists in docs/housekeeping/, then (after the user approves) file a report issue, finding issues and small fixes, and set the marker tag. Use when the user asks for housekeeping, a chore session, a cleanup review, or when a goal was just finished.
---

# Housekeeping session

The process is defined in `docs/housekeeping/README.md` and the checklists next to it. **Read them first, every time**; this skill only says how to run them. Never copy checklist items into this file.

Keep a task list with the phases. All GitHub work uses `gh` on `simonkuhlo/twitch-game-project`; the Project is number 7 of owner `simonkuhlo` (field ids: `gh project field-list 7 --owner simonkuhlo`).

## Phase 1: collect

1. `git fetch --tags origin`, then find the newest `housekeeping/*` tag. If there is none, ask the user for the starting point (a commit, tag or date) and suggest one.
2. Collect from `<tag>..origin/main`: merged PRs (`gh pr list --state merged --search "merged:>=<date>"`), closed issues with their goal (`Parent issue`), closed goals (`gh issue list --state closed --label goal`), new rows in `docs/decisions.md` (`git diff <tag>..origin/main -- docs/decisions.md`).
3. Show the user a short summary grouped by goal and standalone tasks. Keep it to what the project gained, not a commit list.

## Phase 2: check

1. Work on the current `origin/main` (a clean checkout or worktree; never mix in unmerged work).
2. Go through each checklist in `docs/housekeeping/`. For large checklists you may run one subagent per checklist (read-only), giving it the checklist path, the range from phase 1 and the finding format; merge and de-duplicate their results yourself and verify each finding before you show it.
3. For the tracker checklist, start with `uv run python .github/scripts/check_issues.py`: it lists the issues with missing fields or labels, so don't compare lists by hand.
4. Finding format: *what* is wrong, *where* (path:line, issue or PR number), *proposed fix*, and *small fix* or *issue*.
5. End with the question from the process: which checklist item can become a test or lint rule next?
6. **Stop and present** the summary and the numbered findings. Ask the user to approve, drop or change them. File nothing, push nothing and tag nothing before that answer.

## Phase 3: report

Only with the approved list:

1. Search open issues for each *issue* finding (`gh issue list --search "<keywords>"`); extend an existing issue instead of filing a duplicate.
2. File the finding issues with labels, and add each to the Project with `Status`, `Horizon` and `Kind` set (`gh project item-add`, `gh project item-edit`).
3. File the report issue from `report-template.md` in this folder: title `Housekeeping YYYY-MM-DD`, label `housekeeping`, on the Project with `Kind = housekeeping`, `Status = Done`. Link the finding issues as sub-issues: `gh api repos/simonkuhlo/twitch-game-project/issues/<report>/sub_issues -F sub_issue_id=<issue id>` (the numeric `id`, not the number). Those that belong to a goal go below the goal instead; to move one that has a parent, add `-F replace_parent=true`.
4. Small fixes in the repository: branch `chore/housekeeping-YYYY-MM-DD` from `origin/main` (never `housekeeping/…`: that is the tag's name, and a branch of the same name makes `git` refs ambiguous), fix, run all checks from `CLAUDE.md`, commit, open a PR that closes the report issue. Small fixes on GitHub (goals, sub-issues, labels, fields): do them directly and list them in the report.
5. Tag the commit the session checked: `git tag housekeeping/YYYY-MM-DD <commit>` (if that tag exists already, add `-2`, `-3`, … and use the same suffix for the branch and report title); push the tag after the user agrees (it is the starting point of the next session, and the push makes the `Housekeeping due` workflow close the *Housekeeping due* issue; check it did).
6. If the session showed a checklist item is useless or something was missed, change the checklist in the same PR and say so in the report.
