"""Lists open issues whose fields, labels or goal don't follow docs/dev/workflow.md.

Run it with ``uv run python .github/scripts/check_issues.py``. It only reads. It uses your own
``gh`` login, because a workflow's token can't read the fields of a user-owned Project
(docs/decisions.md, 89), so it doesn't run on CI. If the login may not read Projects either:
``gh auth refresh -s read:project``.

Exit code: 0 if everything is fine, 1 if something was found, 2 if GitHub couldn't be asked.
"""

import subprocess
import sys

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from pydantic.alias_generators import to_camel

OWNER = "simonkuhlo"
REPO = "twitch-game-project"
PROJECT = 7

SHAPES = ("goal", "idea", "instruction", "bug")
"""The labels that say what an issue is. One without them is a task."""
STARTED = ("Ready", "In progress")
PROCESS_LABELS = {"documentation", "housekeeping"}
"""Issues about how we work: they need no area or feature."""
REMINDER = "Housekeeping due"
"""The issue a workflow opens and closes by itself (housekeeping-due.sh)."""

QUERY = """
query($owner: String!, $repo: String!, $endCursor: String) {
  repository(owner: $owner, name: $repo) {
    issues(states: OPEN, first: 50, after: $endCursor, orderBy: {field: CREATED_AT, direction: ASC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number
        title
        labels(first: 50) { nodes { name } }
        parent { number state }
        subIssuesSummary { total completed }
        projectItems(first: 20, includeArchived: false) {
          nodes {
            project { number }
            status: fieldValueByName(name: "Status") { ...choice }
            horizon: fieldValueByName(name: "Horizon") { ...choice }
            kind: fieldValueByName(name: "Kind") { ...choice }
            estimate: fieldValueByName(name: "Estimate") {
              ... on ProjectV2ItemFieldNumberValue { number }
            }
          }
        }
      }
    }
  }
}
fragment choice on ProjectV2ItemFieldSingleSelectValue { name }
"""  # noqa: E501


class Answer(BaseModel):
    """A part of GitHub's answer."""

    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True, frozen=True)


class Named(Answer):
    name: str


class Number(Answer):
    number: float


class ProjectRef(Answer):
    number: int


class ProjectItem(Answer):
    """An issue's place on a Project, with its fields."""

    project: ProjectRef
    status: Named | None = None
    horizon: Named | None = None
    kind: Named | None = None
    estimate: Number | None = None


class Nodes[T](Answer):
    nodes: list[T]


class Parent(Answer):
    number: int
    state: str


class SubIssues(Answer):
    total: int
    completed: int


class Issue(Answer):
    number: int
    title: str
    labels: Nodes[Named] = Nodes(nodes=[])
    parent: Parent | None = None
    sub_issues: SubIssues = Field(default=SubIssues(total=0, completed=0), alias="subIssuesSummary")
    project_items: Nodes[ProjectItem] = Nodes(nodes=[])

    @property
    def item(self) -> ProjectItem | None:
        return next((i for i in self.project_items.nodes if i.project.number == PROJECT), None)


class Repository(Answer):
    issues: Nodes[Issue]


class Data(Answer):
    repository: Repository


class Page(Answer):
    data: Data


def problems(issue: Issue) -> list[str]:
    """What is wrong with an open issue, by the rules in docs/dev/workflow.md."""
    labels = {label.name for label in issue.labels.nodes}
    if issue.title == REMINDER and "housekeeping" in labels:
        return []
    return [
        *_field_problems(issue, labels),
        *_label_problems(labels),
        *_goal_problems(issue, labels),
    ]


def _status(issue: Issue) -> str | None:
    return issue.item.status.name if issue.item and issue.item.status else None


def _field_problems(issue: Issue, labels: set[str]) -> list[str]:
    item = issue.item
    if item is None:
        return ["isn't on the Project"]
    fields = {"Status": item.status, "Horizon": item.horizon, "Kind": item.kind}
    found = [f"no {name}" for name, value in fields.items() if value is None]
    if "bug" in labels and item.kind and item.kind.name != "fix":
        found.append(f"is a bug, but its Kind is {item.kind.name}, not fix")

    status = _status(issue)
    if item.estimate is None:
        # A bug is estimated once it is reproduced, and is Ready then.
        if labels.isdisjoint(SHAPES) or "goal" in labels or ("bug" in labels and status in STARTED):
            found.append("no Estimate")
    elif "idea" in labels:
        found.append("is an idea, but has an Estimate")
    elif "instruction" in labels and status != "In progress":
        # One that is carried out as it is gets an estimate when its shape is clear.
        found.append("is an instruction nobody works on, but has an Estimate")
    return found


def _label_problems(labels: set[str]) -> list[str]:
    has_area = any(label.startswith(("area:", "feature:")) for label in labels)
    return [] if has_area or labels & PROCESS_LABELS else ["no area:* or feature:* label"]


def _goal_problems(issue: Issue, labels: set[str]) -> list[str]:
    found: list[str] = []
    if issue.parent and issue.parent.state == "CLOSED":
        found.append(f"is open, but its goal #{issue.parent.number} is closed")
    if "goal" in labels:
        tasks = issue.sub_issues
        if tasks.total and tasks.completed == tasks.total:
            found.append("is an open goal, but all its tasks are closed")
        if not tasks.total and _status(issue) == "Ready":
            found.append("is a Ready goal without tasks")
    return found


def report(issues: list[Issue]) -> tuple[str, bool]:
    """The text to print, and whether everything is fine."""
    found = [(issue, wrong) for issue in issues if (wrong := problems(issue))]
    if not found:
        return f"{len(issues)} open issues, nothing wrong.", True
    lines: list[str] = []
    for issue, wrong in found:
        lines += [f"#{issue.number} {issue.title}", *(f"  - {problem}" for problem in wrong)]
    return "\n".join([*lines, "", f"{len(found)} of {len(issues)} open issues need a look."]), False


def open_issues() -> list[Issue]:
    command = ["gh", "api", "graphql", "--paginate", "--slurp"]
    command += ["-f", f"owner={OWNER}", "-f", f"repo={REPO}", "-f", f"query={QUERY}"]
    answer = subprocess.run(command, capture_output=True, check=True, encoding="utf-8").stdout
    pages = TypeAdapter(list[Page]).validate_json(answer)
    return [issue for page in pages for issue in page.data.repository.issues.nodes]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # titles have emojis; Windows would refuse them
    try:
        issues = open_issues()
    except FileNotFoundError:
        print("The GitHub CLI `gh` isn't installed: https://cli.github.com", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as error:
        print(f"GitHub refused: {error.stderr.strip()}", file=sys.stderr)
        return 2
    except ValidationError as error:
        print(f"GitHub's answer isn't as expected: {error}", file=sys.stderr)
        return 2
    text, fine = report(issues)
    print(text)
    return 0 if fine else 1


if __name__ == "__main__":
    sys.exit(main())
