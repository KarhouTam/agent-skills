"""Unit tests for the standalone CI trigger batch script (pr_trigger_ci.py)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pr_trigger_ci


class FakeGh:
    def __init__(self, prs: dict[int, dict | Exception]) -> None:
        self.prs = prs
        self.calls: list[tuple[str, ...]] = []
        self.approve_error: str | None = None

    def __call__(self, *args: str) -> str:
        self.calls.append(args)
        if args[:2] == ("pr", "view"):
            pr = self.prs[int(args[2])]
            if isinstance(pr, Exception):
                raise pr
            return json.dumps(
                {"state": pr.get("state", "OPEN"), "headRefOid": pr.get("head", "h")}
            )
        if "-X" in args:
            if self.approve_error:
                raise subprocess.CalledProcessError(
                    1, ["gh"], stderr=f"HTTP 403: {self.approve_error}"
                )
            return ""
        url = next(a for a in args if "head_sha=" in a)
        head = url.split("head_sha=")[1].split("&")[0]
        pr = next(p for p in self.prs.values() if isinstance(p, dict) and p.get("head") == head)
        return "".join(f"{json.dumps(run)}\n" for run in pr.get("runs", []))

    @property
    def approvals(self) -> list[str]:
        urls = (next(a for a in call if "/actions/runs/" in a) for call in self.calls if "-X" in call)
        return [url.rsplit("/", 2)[1] for url in urls]


@pytest.fixture
def files(tmp_path, monkeypatch):
    queue = tmp_path / "pr_needs_trigger_ci.txt"
    queue.write_text(
        "# batch one\n"
        "https://github.com/pytorch/pytorch/pull/201\n"
        "https://github.com/pytorch/pytorch/pull/202\n"
        "\n"
        "https://github.com/pytorch/pytorch/pull/203\n"
        "https://github.com/pytorch/pytorch/pull/204\n",
        encoding="utf-8",
    )
    fake = FakeGh(
        {
            201: {"head": "h201", "runs": [{"id": 11, "name": "a"}, {"id": 12, "name": "b"}]},
            202: {"head": "h202", "runs": []},
            203: {"state": "MERGED", "head": "h203"},
            204: {"state": "CLOSED", "head": "h204"},
        }
    )
    monkeypatch.setattr(pr_trigger_ci, "run_gh", fake)
    return queue, fake


def test_draft_is_triggered_and_closed_is_dropped(files):
    queue, fake = files
    outcomes = pr_trigger_ci.run(queue)
    assert {o.entry.number: o.kind for o in outcomes} == {
        201: "triggered",
        202: "clean",
        203: "dropped",
        204: "dropped",
    }
    assert [o.approved for o in outcomes if o.entry.number == 201] == [2]
    assert fake.approvals == ["11", "12"]
    assert queue.read_text(encoding="utf-8") == ""


def test_dry_run_approves_nothing_and_keeps_the_queue(files):
    queue, fake = files
    before = queue.read_text(encoding="utf-8")
    outcomes = pr_trigger_ci.run(queue, dry_run=True)
    assert {o.entry.number: o.kind for o in outcomes}[201] == "triggered"
    assert fake.approvals == []
    assert queue.read_text(encoding="utf-8") == before


def test_already_approved_run_counts_as_triggered(files):
    queue, fake = files
    fake.prs[201] = {"head": "h201", "runs": [{"id": 11, "name": "a"}]}
    fake.approve_error = "This workflow run has already been approved"
    outcomes = pr_trigger_ci.run(queue)
    assert {o.entry.number: o.kind for o in outcomes}[201] == "triggered"


def test_failed_pr_is_kept_for_the_next_run(files):
    queue, fake = files
    fake.prs[202] = subprocess.CalledProcessError(1, ["gh"], stderr="rate limited")
    outcomes = pr_trigger_ci.run(queue)
    errored = {o.entry.number: o for o in outcomes}[202]
    assert errored.kind == "error"
    assert "rate limited" in errored.detail
    assert "kept for retry" in pr_trigger_ci.summarize(outcomes)
    assert queue.read_text(encoding="utf-8") == (
        "# batch one\nhttps://github.com/pytorch/pytorch/pull/202\n\n"
    )
