# How development is organised

Plans and status live on GitHub. The repository holds what the system does today (`docs/`), why it is built that way ([decisions](../decisions.md)) and how we keep it tidy ([housekeeping](../housekeeping/README.md)).

## Units of work

| Unit | What it is | Delivered as |
|------|------------|--------------|
| **Milestone** | A shippable step with a clear "done when" in its description, numbered on (`M13 …`) | One branch and one pull request that closes all its issues; the PR body holds the walkthrough |
| **Issue in a milestone** | One work piece of that milestone | Part of the milestone's PR |
| **Issue without a milestone** | Backlog: a fix, a small feature, an idea | Its own branch and PR that closes it |
| **Parent issue** | A larger theme (e.g. a boss fight) | Nothing by itself: its sub-issues are planned into milestones |

There are no sprints. Work happens in bursts, so the milestone is the rhythm: it ends with something that runs, and with a housekeeping session.

## The Project

The roadmap is the GitHub Project [**Tgame roadmap**](https://github.com/users/simonkuhlo/projects/7), linked to the repository. Every open issue belongs on it.

### Fields

| Field | Values | Meaning |
|-------|--------|---------|
| `Status` | Backlog, Ready, In progress, Done | Backlog: not planned yet. Ready: planned and can be started. Done: closed or merged (set automatically) |
| `Horizon` | Now, Next, Later | Now: the current milestone. Next: the next one or two. Later: ideas worth keeping, not planned. There are no dates: in a hobby project they would be fiction |
| `Kind` | feature, fix, chore, housekeeping | chore: tooling, docs, refactoring with no visible change. housekeeping: reports and what they found |

Area stays on the labels (`area:*`, `feature:*`), the milestone on the issue's milestone; the Project shows both.

### Views

| View | Layout | Settings |
|------|--------|----------|
| Roadmap | Table | Group by `Horizon`, sort by Milestone; hide `Status: Done` |
| Board | Board | Columns by `Status`; filter `milestone:` the current milestone |
| Backlog | Table | Filter `no:milestone is:open` |
| Housekeeping | Table | Filter `kind:housekeeping` (reports and their findings) |

### Workflows

Under the Project's *Workflows*: **Auto-add to project** for `is:issue,pr is:open` from this repository (status Backlog), **Item closed** → Done, **Pull request merged** → Done.

### Filing an issue

1. Title says what should be true afterwards ("Add …", "Fix …").
2. Labels: one or more `area:*` or `feature:*`, plus `bug`/`documentation`/`question` where they fit.
3. On the Project: `Kind`, `Horizon`, `Status` (Backlog, or Ready if it goes into a milestone now).
4. A milestone only when it is planned into one.

### Rebuilding the Project

The Project has no version history and no file in the repository. If it ever has to be rebuilt: create it (`gh project create`), add the fields above with `gh project field-create`, link it with `gh project link`, add the open issues, then create the views and workflows above in the web UI (GitHub has no API for those). Housekeeping reports keep a snapshot of the Roadmap view, so they are its history.

## Decisions

A choice between real options (architecture, game rules, how we work) gets a row in [decisions.md](../decisions.md) in the same PR, with its reason. The PR template asks for it.

## Housekeeping

A [housekeeping session](../housekeeping/README.md) runs at the **end of every milestone**, and also when about **5 pull requests without a milestone** were merged since the last one. It collects what changed, checks the project against checklists and files a report plus issues.
