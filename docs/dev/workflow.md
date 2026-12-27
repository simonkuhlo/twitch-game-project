# How development is organised

Plans and status live on GitHub. The repository holds what the system does today (`docs/`), why it is built that way ([decisions](../decisions.md)) and how we keep it tidy ([housekeeping](../housekeeping/README.md)).

## Units of work

Everything is an issue, so everything lives on the Project and can be created and edited there.

| Unit | What it is | Delivered as |
|------|------------|--------------|
| **Task** | An issue: one piece of work with an `Estimate` | Part of its goal's pull request; a task without a goal (a fix, a small feature) gets its own branch and PR that closes it |
| **Goal** | An issue labelled `goal`; its sub-issues are its tasks, its body says what it is for and when it is done (`Done when: …`) | One branch (`goal/<number>-<slug>`) and one pull request that closes the goal and all its tasks; the PR body holds the walkthrough |
| **Instruction** | An issue labelled `instruction`: something that should be done, but whose size and shape are not clear yet. The assignee works them out and may ask back in the comments | Carried out directly (its own branch and PR, or no code at all) and closed with a summary; or turned into tasks or a goal and closed with links to them |
| **Idea** | An issue labelled `idea`: a suggestion to discuss. No work starts from it | Nothing by itself. Closed *as completed* once it has been turned into goals or tasks (linked in a comment), or *as not planned* when it is dropped (with the reason) |
| **Bug** | An issue labelled `bug`: something that does not work as it should, with the steps to reproduce it. See [bugs](#bugs) | Like a task once it is reproduced and estimated: its own branch (`fix/<number>-<slug>`) and PR that closes it, or a task of a goal. Closed *as not planned* if it can't be reproduced |

A goal can be small (two tasks) or large. A theme too big for one pull request (e.g. a co-op boss fight) is a goal whose sub-issues are smaller goals, each delivered as above. If they should reach streamers together, the parent goal has a branch of its own (`goal/<parent>-<slug>`): the smaller goals' pull requests go into that branch, and a last one brings it to `main`. GitHub closes issues only from pull requests into `main`, so that last one lists every goal and task to close. Milestones are no longer used ([decision #87](../decisions.md)); M0–M15 stay as closed milestones for history.

There are no sprints. Work happens in bursts, so the goal is the rhythm: it ends with something that runs.

Each shape has an issue form in [`.github/ISSUE_TEMPLATE/`](../../.github/ISSUE_TEMPLATE/); blank issues are switched off. The form sets the shape's label (a task has none; a bug gets `bug`). The shape is a label and not a Project field because forms can set labels but not Project fields. `Kind` stays what the work is about (feature, fix, chore, housekeeping) and applies to every shape ([decision #88](../decisions.md)).

### Bugs

Anyone who finds a bug files it with the **Bug** form. It asks for what happened and what should have, the steps to reproduce, how the game was running (`tgame run`, `tgame dev`, tests or CI), the version (`tgame --version`), the operating system, the feature or area, and log output and configuration with secrets removed.

1. *Auto-add to project* puts it on the Project with `Status = Backlog`. `Kind = fix` has to be set by hand: GitHub's built-in Project workflows can only set `Status`, and a workflow's token can't write the fields of a user-owned Project ([decision #101](../decisions.md)). Whoever files it sets `Kind`; the [issue check](#checking-the-issues) catches the ones that were missed.
2. **Triage**: reproduce it, add the `area:*`/`feature:*` label, ask in the comments if something is missing. Once it is reproduced it gets an `Estimate` and is *Ready* like a task; a fix bigger than 8 points becomes a goal.
3. A bug that can't be reproduced any more is closed *as not planned* with a comment.

Every housekeeping report lists the open bugs and how long they have been open. A fixed bug is a closed issue like a task, so it counts towards [housekeeping being due](#housekeeping).

### Estimates

`Estimate` is a number on the Project: **points** of effort, relative to each other, not hours: 1 (trivial), 2, 3, 5, 8. A task bigger than 8 gets split. Every task gets an estimate at the latest when it becomes *Ready*. Ideas and instructions have none: they can't be measured yet. An instruction carried out as it is gets one when its shape is clear.

A goal gets its own estimate when it is created: a rough guess of the whole. The sum of its tasks appears in the *Tasks by goal* view (field sum in the group header); comparing the guess with the sum is how estimates get better.

### Creating a goal

1. In the Project: *Add item* → *Create new issue* in this repository, form **Goal** (it sets the `goal` label). Title: the outcome (`Overlay simulators`). Body: what and why, then `Done when: …`. Add `area:*`/`feature:*` labels.
2. Fields: `Kind`, `Horizon`, `Status`, `Estimate` (the rough guess).
3. In the issue's side panel: *Create sub-issue* (or *Add existing issue*) for each task; give each its `Estimate`.
4. The goal is *Ready* when its tasks are known and estimated.

## The Project

The roadmap is the GitHub Project [**Tgame roadmap**](https://github.com/users/simonkuhlo/projects/7), linked to the repository. Every open issue belongs on it.

### Fields

| Field | Values | Meaning |
|-------|--------|---------|
| `Status` | Backlog, Ready, In progress, Done | Backlog: not planned yet. Ready: planned and can be started. Done: closed or merged (set automatically) |
| `Horizon` | Now, Next, Later, Final polish | Now: the goal being worked on and its tasks. Next: the next one or two. Later: ideas worth keeping, not planned. Final polish: wanted, but only once the game itself is finished, just before a release. There are no dates: in a hobby project they would be fiction |
| `Kind` | feature, fix, chore, housekeeping | chore: tooling, docs, refactoring with no visible change. housekeeping: reports and what they found |
| `Estimate` | Number | Points of effort, see [estimates](#estimates) |

Area stays on the labels (`area:*`, `feature:*`), the goal in GitHub's built-in `Parent issue` field; `Sub-issues progress` shows how many of a goal's tasks are closed.

### Views

| View | Layout | Settings |
|------|--------|----------|
| Roadmap | Table | Filter `is:open`; group by `Horizon`, sort by `Parent issue`; columns `Estimate`, `Parent issue`, `Sub-issues progress` |
| Goals | Table | Filter `label:goal is:open`; columns `Sub-issues progress`, `Estimate`, `Horizon`, `Status` |
| Tasks by goal | Table | Filter `is:open -label:goal`; group by `Parent issue`, field sum `Estimate`. The *No Parent issue* group is the backlog of standalone tasks |
| Board | Board | Columns by `Status`; filter `horizon:Now` |
| Housekeeping | Table | Filter `kind:housekeeping` (reports and their findings) |

### Workflows

Under the Project's *Workflows*: **Auto-add to project** for `is:issue,pr is:open` from this repository (status Backlog), **Item closed** → Done, **Pull request merged** → Done.

### Filing an issue

1. *New issue* in the repository (or *Add item* → *Create new issue* in the Project) and pick the form for its [shape](#units-of-work): **Bug** if something doesn't work as it should, **Idea** if it still needs discussion, **Instruction** if it should be done but needs shaping, **Task** if you can say what "done" is and estimate it, **Goal** for several tasks.
2. Title: tasks and instructions say what should be true afterwards ("Add …", "Fix …"), goals name the outcome, ideas start with `Idea:`, bugs say what goes wrong.
3. Labels: one or more `area:*` or `feature:*`, plus `bug`/`documentation`/`question` where they fit.
4. On the Project: `Kind`, `Horizon`, `Status` (Backlog, or Ready if it is planned now); `Estimate` for tasks and goals.
5. If it belongs to a goal: *Parent issue* in the side panel. A larger topic becomes a [goal](#creating-a-goal).

### Checking the issues

```powershell
uv run python .github/scripts/check_issues.py
```

lists the open issues that miss a field or label or don't fit their goal, each with its number and what is wrong. Every [housekeeping session](../housekeeping/tracker.md) runs it; run it yourself after filing several issues. It only reads, with your own `gh` login, and doesn't run on CI: a workflow's token can't read the fields of a user-owned Project ([decision #89](../decisions.md)). If GitHub refuses, let `gh` read Projects: `gh auth refresh -s read:project`. The rules are in [`check_issues.py`](../../.github/scripts/check_issues.py); change them there when they change on this page.

### Rebuilding the Project

The Project has no version history and no file in the repository. If it ever has to be rebuilt: create it (`gh project create`), add the fields above with `gh project field-create`, link it with `gh project link`, add the open issues, then create the views and workflows above in the web UI (GitHub has no API for those). Housekeeping reports keep a snapshot of the Roadmap view, so they are its history.

## Continuous integration

GitHub Actions runs every check on every pull request, on every push to `main`, and on demand (*Actions → CI → Run workflow*). The workflow is [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml); GitHub starts a fresh virtual machine (a *runner*) per job, checks out the commit and runs the steps.

| Job | Runs on | Steps |
|-----|---------|-------|
| **Lint and types** | Ubuntu | `uv sync --locked` (fails if `uv.lock` is out of date: run `uv lock` and commit it), `ruff check`, `ruff format --check`, `pyright`, `lint-imports`. The four checks all run even if one fails, so one run lists every problem |
| **Tests (ubuntu-latest)**, **Tests (windows-latest)** | Ubuntu, Windows | `uv sync --locked`, install Chromium, `pytest -n auto` (one process per core, see [Testing](architecture.md#testing)). Windows because streamers run the game there |

- uv comes from `astral-sh/setup-uv`, which also caches downloaded packages between runs; uv installs the Python version from `.python-version`.
- On CI (the `CI` environment variable is set) the browser tests **fail** if Chromium is missing instead of being skipped.
- A new push to a pull request cancels the run for the previous push. The workflow has read-only access to the repository and no secrets.
- Actions are **pinned to a commit** (`uses: owner/action@<sha> # vX.Y.Z`): a tag can be moved to other code, a commit can't. Dependabot updates both the commit and the comment.

**Reading a failure:** the pull request shows a red cross next to the failing job; *Details* opens its log with the failing step expanded. Ruff findings are also annotated on the changed lines in *Files changed*. Reproduce locally with the same command (e.g. `uv run pyright`); everything CI runs is in the table above, so a green local run of all of them means a green CI run, apart from Windows/Linux differences.

## Dependency updates

[Dependabot](https://docs.github.com/code-security/dependabot) ([`.github/dependabot.yml`](../../.github/dependabot.yml)) checks once a month for newer versions and opens **one grouped pull request per ecosystem**: Python packages (`uv.lock`) and the actions used by the workflows. CI runs on these pull requests like on any other; merge them when green, or fix what broke on their branch. Housekeeping checks that none are left lying around.

## Releases

A **release** is a git tag `vX.Y.Z` with a GitHub Release (the notes). Nobody writes a version into a file: GitHub works out the next one from the merged pull requests, and the game asks git which release it runs ([`tgame --version`](../guide/cli.md#version)). There is one version for the whole game. The `version = "0.1.0"` in every `pyproject.toml` is a placeholder that stays as it is.

1. **Opening a pull request** gives it a release label from its branch name ([`release-label.yml`](../../.github/workflows/release-label.yml)). It runs only then, so a label you correct by hand stays.

   | Branch | Label | Next version |
   |--------|-------|--------------|
   | `feature/…`, `feat/…`, `goal/…` | `release:feature` | Minor: 0.5.2 → 0.6.0 |
   | `fix/…` | `release:fix` | Patch: 0.5.2 → 0.5.3 |
   | Anything else (`chore/…`, Dependabot) | `release:maintenance` | Patch |
   | Set by hand | `release:breaking` | Minor before 1.0.0. Something streamers have to act on, e.g. a renamed setting |

2. **Merging it** updates the draft of the next release ([`release-draft.yml`](../../.github/workflows/release-draft.yml)): notes grouped by label, and the version from the largest change since the last release. Five features still make one minor step.
3. **Publishing the draft** (*Releases* → the draft → *Edit* → *Publish release*) creates the tag on the current `main`. Do it when streamers should update, for example after a goal. The version and the notes can be edited before.

Both workflows use [Release Drafter](https://github.com/release-drafter/release-drafter), configured in [`.github/release-drafter.yml`](../../.github/release-drafter.yml). It compares with the last *published* release, so without one the draft stays empty. For 1.0.0, change the version in the draft before publishing it, and set `semver-increment: major` for breaking changes in the configuration.

Releases have no installer or other files yet: the game still runs from a clone, and `git pull` brings the tags along. Tags named `housekeeping/…` are not releases.

## Security alerts

Turned on in *Settings → Advanced Security*; like the ruleset, these settings live only on GitHub, so this section is their documentation. Alerts show on the repository's *Security* tab.

- **Dependabot alerts** report dependencies with a known vulnerability, and **Dependabot security updates** open a pull request with the fixed version right away, without waiting for the monthly check above.
- **Secret scanning** searches the repository and its history for tokens of known providers. **Push protection** refuses a push that contains one: take the secret out of the commit (it belongs in a `*.local.toml` file, see [Configuration](../guide/configuration.md)) and push again. A secret that did get out must be revoked, deleting it isn't enough.

## Protected `main`

The repository ruleset **Protect-main** (*Settings → Rules → Rulesets*) applies to the default branch:

- `main` can't be deleted or force-pushed.
- Changes reach `main` only through a pull request (no approval needed: one-person project).
- The status checks **Lint and types**, **Tests (ubuntu-latest)** and **Tests (windows-latest)** must pass before merging. Renaming a job in `ci.yml` means updating the ruleset too, or pull requests wait forever for a check that no longer exists.

Like the Project, the ruleset lives only on GitHub; this section is its documentation.

## Decisions

A choice between real options (architecture, game rules, how we work) gets a row in [decisions.md](../decisions.md) in the same PR, with its reason. The PR template asks for it.

## Housekeeping

A [housekeeping session](../housekeeping/README.md) collects what changed, checks the project against checklists and files a report plus issues. Housekeeping is **due when 5 or more tasks or instructions were closed as completed** since the last session's tag. The workflow [`housekeeping-due.yml`](../../.github/workflows/housekeeping-due.yml) counts them and opens a *Housekeeping due* issue; it closes that issue again when the session pushes its tag. The session itself is started by hand: run the `housekeeping` skill in Claude Code when the issue appears, or earlier (for example right after a large goal).
