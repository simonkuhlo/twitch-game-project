# Housekeeping

A housekeeping session keeps the project clean and its state known. It runs at the **end of every milestone**, and also when about **5 pull requests without a milestone** were merged since the last session ([workflow](../dev/workflow.md#housekeeping)). Run it with the `housekeeping` skill (`.claude/skills/housekeeping/`), which follows this page.

## The three phases

### 1. Collect

Everything since the last session. Each session ends by tagging the commit it checked with `housekeeping/YYYY-MM-DD`; the newest such tag is the starting point:

```powershell
git tag --list "housekeeping/*" --sort=-creatordate
git log --oneline housekeeping/2026-12-20..origin/main
```

From that range: merged pull requests, closed issues, milestones closed, decisions added to [decisions.md](../decisions.md). Present it as a short summary of what the project gained, grouped by milestone and backlog work.

### 2. Check

Go through every checklist below on the current `main`. Each finding gets: what is wrong, where (file and line or issue number), and a proposed fix. Findings are only proposals until phase 3.

| Checklist | What it covers |
|-----------|----------------|
| [structure.md](structure.md) | The design rules that no tool checks yet |
| [docs.md](docs.md) | Docs describe today; decisions are recorded |
| [tracker.md](tracker.md) | Issues, milestones and the Project agree with each other and with the code |
| [leftovers.md](leftovers.md) | Things nobody uses any more |

Every session ends phase 2 with one question: **which checklist item can become a test or lint rule next?** If there is one, it becomes a finding too. Checklists should shrink over time; what a tool can check belongs in `uv run pytest`, `ruff`, `pyright` or `lint-imports`, not here.

### 3. Report

1. **Present** the collected work and all findings, and get them approved (and edited) before anything is filed.
2. **Triage** each approved finding:
   - *Small fix* (a typo, a stale link, a wrong milestone on a closed issue): fix it directly, in the housekeeping branch or on GitHub.
   - *Real work*: an issue. Search open issues first; extend an existing one instead of filing a duplicate. Labels as in [filing an issue](../dev/workflow.md#filing-an-issue), `Kind` as fits the work.
3. **File the report** as an issue labelled `housekeeping` (`Kind = housekeeping`, `Status = Done`), titled `Housekeeping YYYY-MM-DD`, using the [report template](../../.claude/skills/housekeeping/report-template.md). Finding issues are its sub-issues. The report holds a snapshot of the Roadmap view (open issues by Horizon and milestone): the Project has no history, so the reports are its history.
4. **Open a PR** for the small fixes in the repository (branch `chore/housekeeping-YYYY-MM-DD`; not `housekeeping/…`, which is the tag's name), closing the report issue. Without repository changes, close the report issue directly.
5. **Tag** the commit the session checked (the `main` it started on): `git tag housekeeping/YYYY-MM-DD <commit>` and push the tag. The next session starts there.
6. **Improve the process**: if a checklist item was useless or something was missed, change the checklist in the same PR.
