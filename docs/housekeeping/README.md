# Housekeeping

A housekeeping session keeps the project clean and its state known. Run it with the `housekeeping` skill (`.claude/skills/housekeeping/`), which follows this page.

## When it is due

Housekeeping is **due when 5 or more tasks or instructions were closed as completed** since the last session's tag. The workflow [`housekeeping-due.yml`](../../.github/workflows/housekeeping-due.yml) counts them and opens a *Housekeeping due* issue; it closes that issue again when the session pushes its tag. The session itself is started by hand: run the `housekeeping` skill in Claude Code when the issue appears, or earlier (for example right after a large goal).

The workflow runs when an issue is closed, when a `housekeeping/*` tag is pushed, every Monday as a safety net, and on demand (*Actions → Housekeeping due → Run workflow*). It counts issues closed *as completed* after the commit of the newest `housekeeping/*` tag (plus two minutes, because GitHub closes the issues of a merged pull request just after its merge commit), leaving out goals (their tasks count), ideas and housekeeping issues (fixed bugs count like tasks); the threshold is `THRESHOLD` in the workflow file. The logic is in [`.github/scripts/housekeeping-due.sh`](../../.github/scripts/housekeeping-due.sh); `DRY_RUN=1 REPO=simonkuhlo/twitch-game-project THRESHOLD=5 bash .github/scripts/housekeeping-due.sh` shows locally what it would do. It counts closed issues, not points, because a workflow's token can't read the fields of a user-owned Project ([decision #89](../decisions.md)).

## The three phases

### 1. Collect

Everything since the last session. Each session ends by tagging the commit it checked with `housekeeping/YYYY-MM-DD` (a second session on the same day adds `-2`, then `-3`, to the tag, the branch and the report title); the newest such tag is the starting point:

```powershell
git tag --list "housekeeping/*" --sort=-creatordate
git log --oneline housekeeping/2026-12-20..origin/main
```

From that range: merged pull requests, closed issues, goals closed, decisions added to [decisions.md](../decisions.md). Present it as a short summary of what the project gained, grouped by goal and standalone tasks.

### 2. Check

Go through every checklist below on the current `main`. Each finding gets: what is wrong, where (file and line or issue number), and a proposed fix. Findings are only proposals until phase 3.

| Checklist | What it covers |
|-----------|----------------|
| [structure.md](structure.md) | The design rules that no tool checks yet |
| [docs.md](docs.md) | Docs describe today; decisions are recorded |
| [tracker.md](tracker.md) | Issues, goals and the Project agree with each other and with the code |
| [leftovers.md](leftovers.md) | Things nobody uses any more |

Every session ends phase 2 with one question: **which checklist item can become a test or lint rule next?** If there is one, it becomes a finding too. Checklists should shrink over time; what a tool can check belongs in `uv run pytest`, `ruff`, `pyright` or `lint-imports`, not here.

### 3. Report

1. **Present** the collected work and all findings, and get them approved (and edited) before anything is filed.
2. **Triage** each approved finding:
   - *Small fix* (a typo, a stale link, a missing `Estimate`): fix it directly, in the housekeeping branch or on GitHub.
   - *Real work*: an issue. Search open issues first; extend an existing one instead of filing a duplicate. Labels as in [filing an issue](../dev/workflow.md#filing-an-issue), `Kind` as fits the work.
3. **File the report** as an issue labelled `housekeeping` (`Kind = housekeeping`, `Status = Done`), titled `Housekeeping YYYY-MM-DD`, using the [report template](../../.claude/skills/housekeeping/report-template.md). Finding issues are its sub-issues, until a goal takes them on: an issue has only one parent, and the report's table still names them. The report lists the open bugs with their age and holds a snapshot of the Roadmap view (open issues by Horizon and goal): the Project has no history, so the reports are its history.
4. **Open a PR** for the small fixes in the repository (branch `chore/housekeeping-YYYY-MM-DD`; not `housekeeping/…`, which is the tag's name), closing the report issue. Without repository changes, close the report issue directly.
5. **Tag** the commit the session checked (the `main` it started on): `git tag housekeeping/YYYY-MM-DD <commit>` and push the tag. The next session starts there, and the *Housekeeping due* issue closes by itself.
6. **Improve the process**: if a checklist item was useless or something was missed, change the checklist in the same PR.
