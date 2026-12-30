# Project blueprint

How this project is structured, managed and kept tidy, written as a guide for setting up **other** projects the same way. It works for any language; this project's Python tooling is the example.

It is meant for a person working with Claude Code. Parts 1–5 explain the system and its reasons. [Part 6](#6-setting-up-a-new-project) is the setup in order, and [part 7](#7-files-to-copy) lists the files to copy and what to change in them.

To use it in a new project, tell Claude there:

> Set this project up following https://github.com/simonkuhlo/twitch-game-project/blob/main/docs/dev/project-blueprint.md. Ask me the questions from step 1 first.

This page is a summary. The rules this project follows itself are in [workflow.md](workflow.md), [architecture.md](architecture.md) and [housekeeping](../housekeeping/README.md).

## 1. The idea

Every kind of information has **one home**, and as many rules as possible are **checked by a tool**.

| Question | Home | Never in |
|----------|------|----------|
| What does the system do today? | `docs/` and each feature's own README | Issues |
| Why is it built this way? | [`docs/decisions.md`](../decisions.md) | Only in a pull request |
| What is planned, and what is its status? | GitHub issues and the Project | `docs/` |
| How do we work here? | [`docs/dev/workflow.md`](workflow.md) | Someone's memory |
| What must Claude always follow? | [`CLAUDE.md`](../../CLAUDE.md): short, linking to the rest | Repeated prompts |
| What changed? | Pull requests (with walkthrough) and release notes | A changelog written by hand |

The loop: an issue is shaped and estimated → it is built on a branch, with tests, docs and decisions in the same pull request → CI has to be green to merge → after enough closed work, a housekeeping session looks for what slipped through → its findings become issues, and ideally new automatic checks.

## 2. Project structure

### Repository layout

```
CLAUDE.md               design rules and working conventions, read by Claude in every session
README.md               what it is, how to run it, the commands
.claude/skills/         routines Claude can run (housekeeping)
.github/                issue forms, PR template, workflows, their scripts, Dependabot
docs/
  README.md             table of contents and the status table (what exists)
  decisions.md          numbered decisions with reasons
  guide/                for people who use the system
  dev/                  for people who change it: architecture, workflow, how to extend it
  housekeeping/         the housekeeping process and its checklists
packages/               shared libraries        \
services/               infrastructure           } this project's code; choose your own split
features/<name>/        one folder per feature  /
config/                 settings people edit; secrets go in git-ignored *.local.* files
```

### Design rules

`CLAUDE.md` starts with a few non-negotiable rules. These carry over to most projects:

- **Configuration over code:** values someone may want to tune are typed settings, not literals.
- **Features are self-contained:** code, defaults, assets, tests and docs of a feature live in one folder. Adding or removing it needs no edits elsewhere.
- **Infrastructure knows no feature.** If a feature needs something new from it, the generic interface is extended.
- **Dependencies point one way,** and parts talk through a defined interface (here: messages on a bus).
- **Strict typing,** with no untyped escape hatches.

*The admin area stays complete* and *Presentation is swappable* belong to this project. Replace them with what your project must never lose. A rule is worth having if breaking it would be expensive to undo, and if you can tell whether it was broken.

### Rules that check themselves

| Rule | Checked here by | In another stack |
|------|-----------------|------------------|
| Style, format | ruff | Any linter and formatter |
| Types | pyright strict | The compiler or type checker, in strict mode |
| Who may import whom | import-linter (`lint-imports`) | e.g. dependency-cruiser, ArchUnit |
| Infrastructure names no feature | [`test_boundaries.py`](../../services/manager/tests/test_boundaries.py) | A test that searches the source files |
| Settings and features are documented, links work | [`test_docs.py`](../../services/manager/tests/test_docs.py) | The same kind of test, or a link checker |
| Declared dependencies are the used ones | [`test_dependencies.py`](../../services/manager/tests/test_dependencies.py) | e.g. knip, cargo-machete |
| Issues have their fields and labels | [`check_issues.py`](../../.github/scripts/check_issues.py) | Can be used unchanged apart from its constants |

### Documentation

- A change to behaviour updates its page **in the same pull request**. `docs/` never describes plans.
- A choice between real options gets a row in `decisions.md`: number, decision, why, and which option was rejected. Rows are never deleted or renumbered, because other pages refer to them. A row that changes an older one names it, and the older one points back.
- A feature documents itself in its own folder. A README that gets long is split by topic, and stays as the overview.

## 3. Project management

### Units of work

Everything is an issue. Its *shape* is a label, set by its issue form; blank issues are off.

| Shape | When | Delivered as |
|-------|------|--------------|
| **Task** (no label) | You can say when it is done, and estimate it | A pull request, or part of its goal's |
| **Goal** | Several tasks with one outcome; the tasks are its sub-issues | One branch and one pull request that closes the goal and all its tasks |
| **Instruction** | It should be done, but its size is unclear. Whoever takes it works that out and asks back | Done directly, or turned into tasks or a goal |
| **Idea** | It needs discussion. No work starts from it | Tasks or a goal, or dropped with a reason |
| **Bug** | Something doesn't work as it should | Reproduced first, then handled like a task |

There are no sprints, dates or milestones: work happens in bursts, and a goal ends with something that runs. Effort is estimated in **points** (1, 2, 3, 5, 8), relative and not in hours; anything bigger than 8 is split. A goal gets a rough guess of its own, which is later compared with the sum of its tasks.

### The GitHub Project

| Field | Values | Answers |
|-------|--------|---------|
| `Status` | Backlog, Ready, In progress, Done | Can it be started? |
| `Horizon` | Now, Next, Later, Final polish | When, roughly? *Now* is only the current goal |
| `Kind` | feature, fix, chore, housekeeping | What is it about? |
| `Estimate` | Number | How much effort? |

The area is a label (`area:*`, `feature:*`), and the goal is GitHub's own *Parent issue*. The five views and the built-in workflows are listed in [The Project](workflow.md#the-project).

### Branches, pull requests, releases

- `goal/<number>-<slug>`, `feature/<number>-<slug>`, `fix/<number>-<slug>`, `chore/<number>-<slug>`. The prefix decides the release label.
- The pull request says `Closes #n` for every issue it finishes, and its checklist asks for checks, docs, decisions and Project fields. A goal's pull request also has a **walkthrough** that explains what was built.
- `main` accepts only pull requests with green CI. No approval is required, because this is a one-person project; a team should require one.
- [Release Drafter](workflow.md#releases) keeps a draft with the next version and notes. A person publishes it.

## 4. Routines

| When | What happens | Who starts it |
|------|--------------|---------------|
| Every change | All checks locally, then the pull request with docs and decisions | You or Claude |
| Every pull request | CI; the release label from the branch name | GitHub |
| Every merge | Issues close and move to *Done*, the branch is deleted, the release draft is updated | GitHub |
| End of a goal | The walkthrough; publish a release if users should update | You |
| Every month | Dependabot opens one grouped pull request per ecosystem; merge it when green | GitHub, then you |
| 5 closed tasks or instructions | A *Housekeeping due* issue appears; run the `housekeeping` skill | GitHub, then you |

### Housekeeping

The part that keeps everything else true. A session has three phases:

1. **Collect** what was merged, closed and decided since the last session's `housekeeping/YYYY-MM-DD` tag.
2. **Check** `main` against four checklists: [structure](../housekeeping/structure.md), [docs](../housekeeping/docs.md), [tracker](../housekeeping/tracker.md) and [leftovers](../housekeeping/leftovers.md).
3. **Report**, but only after you approved the findings: small fixes in one pull request, real work as issues, a report issue with a snapshot of the roadmap, and the new tag.

Each session ends with the question **which checklist item can become a test or lint rule next?** The checklists should shrink over time.

The process is written in `docs/housekeeping/`. The [skill](../../.claude/skills/housekeeping/SKILL.md) only says how to run it and refers there, so there is one version to maintain.

## 5. Working with Claude

- **`CLAUDE.md` is the contract.** It holds rules and commands, and links to pages for details. When Claude gets something wrong twice, the fix is a rule there, or better a test.
- **You decide, Claude builds.** Claude asks when options really differ, and the decision row notes *(chosen by the user)*. Goals are built fully, then explained, with a focus on what is new to you.
- **Approval comes before anything is filed.** Housekeeping stops after its findings; pushing its tag needs a yes too.
- **Routines that repeat become skills** in `.claude/skills/`, versioned with the project.
- **Give Claude a safe place to try things.** Here that is a [sandbox](sandbox.md) with demo data that can't touch the live system.

## 6. Setting up a new project

In this order: later steps need earlier ones. **You** marks what needs GitHub's web pages or your decision; Claude can do the rest. In the commands, replace what is in `<…>`.

### Step 1: decide (you)

- What is the project, who uses it, and how does it run (app, library, website)?
- Language, tools, and the operating systems CI has to cover.
- Public or private? On GitHub's free plan, rulesets and secret scanning are only for public repositories; check the current plans if yours is private.
- Which three to six design rules are non-negotiable?
- Which areas does it have (they become `area:*` labels)?
- What should you learn from it? That decides what walkthroughs explain.
- Which optional parts do you want? See [Start smaller](#start-smaller).

### Step 2: repository and checks

1. Create the repository with a minimal program that runs, and one test.
2. Set up formatter, linter, strict types and tests. Each is **one command**, listed in `README.md` and `CLAUDE.md`.
3. Add `.gitignore` (including local config and secrets) and `.gitattributes` (line endings).
4. Write `CLAUDE.md`: a paragraph on the project with links, the design rules, the working conventions.

### Step 3: documentation

1. Create the `docs/` structure from [part 2](#repository-layout), with a table of contents and a status table in `docs/README.md`.
2. Adapt `workflow.md`. Remove what you don't use; a described routine nobody follows is worse than none.
3. Start `decisions.md` with the choices from step 1.
4. Add a test that finds broken links.

### Step 4: labels and repository settings

Let `gh` edit Projects, then copy this project's labels:

```powershell
gh auth refresh -s project
```

```powershell
gh label clone simonkuhlo/twitch-game-project --repo <owner>/<repo>
```

Delete the `area:*` and `feature:*` labels that don't fit and create your own. The issue forms, Dependabot and the housekeeping workflow need theirs to exist: `goal`, `idea`, `instruction`, `bug`, `housekeeping`, `area:tooling`.

**You**, in *Settings*: turn on *Automatically delete head branches*, and in *Advanced Security* Dependabot alerts, Dependabot security updates, secret scanning and push protection.

### Step 5: the Project

Copying keeps fields, views and most workflows. The original is private, so this works only with an account that can open it:

```powershell
gh project copy 7 --source-owner simonkuhlo --target-owner <owner> --title "<name> roadmap"
```

```powershell
gh project link <project number> --owner <owner> --repo <owner>/<repo>
```

Without access, create it by hand from [Fields](workflow.md#fields), [Views](workflow.md#views) and [Workflows](workflow.md#workflows).

**You**, in the Project: turn on *Auto-add to project* for the new repository (it is never copied), and check that *Item closed* and *Pull request merged* set `Done`.

### Step 6: GitHub files

Copy the files from [part 7](#7-files-to-copy) and adapt them. Open this as the first pull request, so that CI runs once.

### Step 7: protect `main` (you)

Do this only after CI has run: the required checks are chosen by job name. In *Settings → Rules → Rulesets*, create the ruleset described in [Protected `main`](workflow.md#protected-main), or export it from this repository and import it there. Then put your job names in as required checks: a check that doesn't exist blocks every pull request.

### Step 8: start the routines

1. **Housekeeping** counts from its newest tag and does nothing without one. Set the first when the setup is merged:

   ```powershell
   git tag housekeeping/<YYYY-MM-DD> origin/main
   ```

   ```powershell
   git push origin housekeeping/<YYYY-MM-DD>
   ```

2. **Releases:** the draft compares with the last *published* release and stays empty without one, so publish a first release (for example `v0.0.1`).
3. File the first goal with its tasks, and set their fields.

### Step 9: check that it works

- [ ] A new issue only offers the five forms, sets the right label, and appears on the Project as *Backlog*.
- [ ] A direct push to `main` is refused, and so is merging a pull request with red CI.
- [ ] A pull request from a `fix/…` branch gets `release:fix`. After merging it, its issue is closed and *Done*, the branch is gone, and the release draft lists it.
- [ ] `check_issues.py` finds nothing wrong.
- [ ] *Actions → Housekeeping due → Run workflow* succeeds, and its log names your tag.
- [ ] A new Claude session can say from `CLAUDE.md` alone how to run the checks and where plans belong.

## 7. Files to copy

"As it is" means no changes are needed if you keep the labels and paths of this guide.

| File | What to change |
|------|----------------|
| [`CLAUDE.md`](../../CLAUDE.md) | Use as an outline. Replace the project text, design rules, commands, repository and Project names |
| [`docs/dev/workflow.md`](workflow.md) | Names and links, the CI table, the branch table. Drop the history (milestones, links to decisions) |
| [`docs/decisions.md`](../decisions.md) | Keep only the introduction on adding and changing decisions, without its line on number ranges; start at 1 |
| [`1-task.yml`](../../.github/ISSUE_TEMPLATE/1-task.yml), [`2-goal.yml`](../../.github/ISSUE_TEMPLATE/2-goal.yml), [`3-instruction.yml`](../../.github/ISSUE_TEMPLATE/3-instruction.yml), [`4-idea.yml`](../../.github/ISSUE_TEMPLATE/4-idea.yml) | Example titles, and who benefits in the idea form |
| [`5-bug.yml`](../../.github/ISSUE_TEMPLATE/5-bug.yml) | How the program is run, the version command, operating systems, areas, config format |
| [`ISSUE_TEMPLATE/config.yml`](../../.github/ISSUE_TEMPLATE/config.yml) | As it is |
| [`pull_request_template.md`](../../.github/pull_request_template.md) | The check commands, the docs paths, who has to act on a breaking change |
| [`dependabot.yml`](../../.github/dependabot.yml) | The package ecosystem (`uv` → `npm`, `cargo`, …) |
| [`ci.yml`](../../.github/workflows/ci.yml) | Setup steps, commands, operating systems. Keep: read-only permissions, actions pinned to a commit, all checks running even if one fails, cancelling outdated runs |
| [`release-drafter.yml`](../../.github/release-drafter.yml), [`release-draft.yml`](../../.github/workflows/release-draft.yml), [`release-label.yml`](../../.github/workflows/release-label.yml) | As they are. From 1.0.0 on, set breaking changes to `semver-increment: major` |
| [`housekeeping-due.yml`](../../.github/workflows/housekeeping-due.yml), [`housekeeping-due.sh`](../../.github/scripts/housekeeping-due.sh) | `THRESHOLD` if 5 doesn't fit |
| [`check_issues.py`](../../.github/scripts/check_issues.py) and [its tests](../../.github/scripts/tests/test_check_issues.py) | `OWNER`, `REPO`, `PROJECT`. It needs Python and Pydantic; in a project without Python, run it with `uv run --no-project --with pydantic python .github/scripts/check_issues.py` |
| [Housekeeping process](../housekeeping/README.md) and checklists | The process: names and links. [`tracker.md`](../housekeeping/tracker.md): nearly as it is. [`structure.md`](../housekeeping/structure.md): one item per design rule no tool checks. [`docs.md`](../housekeeping/docs.md) and [`leftovers.md`](../housekeeping/leftovers.md): paths and search commands |
| [Housekeeping skill](../../.claude/skills/housekeeping/SKILL.md) and [report template](../../.claude/skills/housekeeping/report-template.md) | Skill: repository, Project number and owner. Template: as it is |

Afterwards, search the new repository for leftovers of this one: `simonkuhlo`, `twitch`, `tgame`, `tg_`, `streamer`, `cards`.

### Start smaller

Not every project needs all of it from the first day. Add a part when its absence starts to hurt.

| From the start | Once there is regular work | Only if it fits |
|----------------|----------------------------|-----------------|
| `CLAUDE.md`, one-command checks, CI, protected `main`, `docs/` with decisions, the task and bug forms | The Project with its fields, goals, estimates, Dependabot, housekeeping | Releases (someone installs updates), import rules (several packages), a sandbox (there is live data to protect), several operating systems in CI |

## 8. Pitfalls

- **A workflow's token can't read or write the fields of a Project owned by a user.** That is why `Kind` is set by hand, `check_issues.py` runs locally, and housekeeping counts closed issues instead of points.
- **Issue forms can set labels but not Project fields.** That is why the shape is a label.
- **Issues only close by themselves when the pull request goes into the default branch,** and only with `Closes #n` for each one.
- **The Project and the ruleset exist only on GitHub,** without version history. Describe them in `workflow.md`, so that they can be rebuilt.
- **Renaming a CI job blocks all pull requests** until the ruleset has the new name.
- **Don't name a branch like a tag.** The tag is `housekeeping/<date>`, so the branch is `chore/housekeeping-<date>`.
