"""The rules of the issue check, without asking GitHub."""

import subprocess

import check_issues
import pytest
from check_issues import Issue, Named, Nodes, Number, Parent, ProjectItem, ProjectRef, SubIssues


def choice(name: str | None) -> Named | None:
    return Named(name=name) if name else None


def issue(
    *labels: str,
    status: str | None = "Backlog",
    horizon: str | None = "Later",
    kind: str | None = "feature",
    estimate: float | None = None,
    project: int = check_issues.PROJECT,
    parent: Parent | None = None,
    tasks: tuple[int, int] = (0, 0),
    title: str = "Something",
) -> Issue:
    item = ProjectItem(
        project=ProjectRef(number=project),
        status=choice(status),
        horizon=choice(horizon),
        kind=choice(kind),
        estimate=None if estimate is None else Number(number=estimate),
    )
    return Issue(
        number=1,
        title=title,
        labels=Nodes(nodes=[Named(name=label) for label in labels]),
        parent=parent,
        sub_issues=SubIssues(completed=tasks[0], total=tasks[1]),
        project_items=Nodes(nodes=[item]),
    )


OPEN = Parent(number=9, state="OPEN")
CLOSED = Parent(number=9, state="CLOSED")


@pytest.mark.parametrize(
    "fine",
    [
        issue("area:game", estimate=3),
        issue("feature:x", estimate=3, parent=OPEN),
        issue("housekeeping", estimate=1),
        issue("area:game", "goal", estimate=8, status="Ready", tasks=(1, 2)),
        issue("area:game", "goal", estimate=8),  # its tasks aren't known yet
        issue("area:game", "idea"),
        issue("area:game", "instruction"),
        issue("area:game", "instruction", estimate=2, status="In progress"),
        issue("area:game", "bug", kind="fix"),
        issue("area:game", "bug", kind="fix", status="Ready", estimate=1),
        issue("housekeeping", title="Housekeeping due", kind=None, horizon=None),
    ],
)
def test_nothing_wrong(fine: Issue):
    assert check_issues.problems(fine) == []


@pytest.mark.parametrize(
    ("wrong", "expected"),
    [
        (issue("area:game", project=99), ["isn't on the Project"]),
        (
            issue("area:game", status=None, horizon=None, kind=None, estimate=1),
            ["no Status", "no Horizon", "no Kind"],
        ),
        (issue("area:game"), ["no Estimate"]),
        (issue("area:game", "goal"), ["no Estimate"]),
        (issue("area:game", "bug", kind="fix", status="Ready"), ["no Estimate"]),
        (issue("area:game", "idea", estimate=1), ["is an idea, but has an Estimate"]),
        (
            issue("area:game", "instruction", estimate=1),
            ["is an instruction nobody works on, but has an Estimate"],
        ),
        (issue("area:game", "bug"), ["is a bug, but its Kind is feature, not fix"]),
        (issue("area:game", "bug", kind=None), ["no Kind"]),
        (issue("question", estimate=1), ["no area:* or feature:* label"]),
        (issue("area:game", estimate=1, parent=CLOSED), ["is open, but its goal #9 is closed"]),
        (
            issue("area:game", "goal", estimate=1, tasks=(2, 2)),
            ["is an open goal, but all its tasks are closed"],
        ),
        (
            issue("area:game", "goal", estimate=1, status="Ready"),
            ["is a Ready goal without tasks"],
        ),
    ],
)
def test_says_what_is_wrong(wrong: Issue, expected: list[str]):
    assert check_issues.problems(wrong) == expected


ANSWER = """[{"data": {"repository": {"issues": {"nodes": [
  {"number": 5, "title": "Fine 🎉", "labels": {"nodes": [{"name": "area:game"}]}, "parent": null,
   "subIssuesSummary": {"total": 0, "completed": 0},
   "projectItems": {"nodes": [{"project": {"number": 7}, "status": {"name": "Ready"},
     "horizon": {"name": "Now"}, "kind": {"name": "fix"}, "estimate": {"number": 2}}]}}]}}}},
 {"data": {"repository": {"issues": {"nodes": [
  {"number": 6, "title": "Lost", "labels": {"nodes": []}, "parent": {"number": 2, "state": "CLOSED"},
   "subIssuesSummary": {"total": 0, "completed": 0}, "projectItems": {"nodes": []}}]}}}}]"""  # noqa: E501


def answer_with(monkeypatch: pytest.MonkeyPatch, stdout: str) -> None:
    def run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 0, stdout)

    monkeypatch.setattr(subprocess, "run", run)


def test_reads_every_page_and_lists_what_is_wrong(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    answer_with(monkeypatch, ANSWER)
    assert check_issues.main() == 1
    assert capsys.readouterr().out.splitlines() == [
        "#6 Lost",
        "  - isn't on the Project",
        "  - no area:* or feature:* label",
        "  - is open, but its goal #2 is closed",
        "",
        "1 of 2 open issues need a look.",
    ]


def test_says_so_if_everything_is_fine(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    answer_with(monkeypatch, "[]")
    assert check_issues.main() == 0
    assert capsys.readouterr().out == "0 open issues, nothing wrong.\n"


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (FileNotFoundError("gh"), "isn't installed"),
        (subprocess.CalledProcessError(1, "gh", stderr="missing scope\n"), "missing scope"),
    ],
)
def test_never_calls_it_fine_without_an_answer(
    error: Exception,
    message: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    def fail(*_: object, **__: object) -> None:
        raise error

    monkeypatch.setattr(subprocess, "run", fail)
    assert check_issues.main() == 2
    assert message in capsys.readouterr().err
