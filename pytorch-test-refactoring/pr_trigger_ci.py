#!/usr/bin/env python3
"""Start CI for every PR queued in a text file, then empty the file.

Reads ``agent_space/pr_needs_trigger_ci.txt`` (one GitHub PR URL per line;
blank lines and ``#`` comments are ignored) and, in one pass, approves every
workflow run that GitHub is holding for that PR's head commit — the runs that
sit at ``conclusion == "action_required"`` until someone explicitly lets them
start. Approving them is what actually starts CI.

Draft PRs are processed like any other, because their runs are gated the same
way. Only a closed or merged PR is skipped, so the queue drains instead of
accumulating dead entries. PRs are handled in a small worker pool, since each
one costs a couple of network round-trips.

A pass removes the lines it settled (triggered, already running, or dropped)
and leaves the ones that failed in place, so a dropped connection costs a retry
rather than losing the PR: re-running the same command picks them up. When every
PR settles the queue is emptied outright.

``--dry-run`` prints the decisions without approving runs or touching the file.
Transient network failures are retried before a PR is reported as an error.
Exit status is 1 when any ``gh`` call failed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parent
QUEUE_REL = Path("agent_space") / "pr_needs_trigger_ci.txt"

_ALREADY_APPROVED = ("already been approved", "already approved")
_RUNS_PER_PAGE = 100
_WORKERS = 4

# The API sits behind a proxy here that resets connections now and then. A
# failure now keeps its line for the next run, but a retry is still cheaper than
# making the user re-run the whole pass for one flaky call.
_TRANSIENT = ("connection reset", "connection refused", "timeout", "timed out", "eof", "502", "503", "504")
_ATTEMPTS = 4

_PR_URL = re.compile(
    r"https?://(?:www\.)?github\.com/([^/\s]+)/([^/\s]+)/pull(?:s)?/(\d+)"
)

KINDS = ("triggered", "clean", "dropped", "error")


@dataclass(frozen=True)
class Entry:
    """One PR URL from the queue file."""

    repo: str  # "owner/name"
    number: int
    url: str

    @property
    def key(self) -> tuple[str, int]:
        return self.repo, self.number


@dataclass
class Outcome:
    entry: Entry
    kind: str
    detail: str = ""
    approved: int = 0


# ── queue file ──────────────────────────────────────────────────────


def parse_entry(line: str) -> Entry | None:
    m = _PR_URL.search(line)
    if m is None:
        return None
    owner, name, number = m.group(1), m.group(2), int(m.group(3))
    return Entry(f"{owner}/{name}", number, f"https://github.com/{owner}/{name}/pull/{number}")


def read_entries(path: Path) -> list[Entry]:
    if not path.exists():
        return []
    entries: list[Entry] = []
    seen: set[tuple[str, int]] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        entry = parse_entry(line)
        if entry is not None and entry.key not in seen:
            seen.add(entry.key)
            entries.append(entry)
    return entries


# ── gh ──────────────────────────────────────────────────────────────


def run_gh(*args: str) -> str:
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            result = subprocess.run(
                ["gh", *args], check=True, capture_output=True, text=True
            )
        except FileNotFoundError as exc:
            raise RuntimeError("gh CLI not found on PATH") from exc
        except subprocess.CalledProcessError as exc:
            stderr = (exc.stderr or "").lower()
            if attempt == _ATTEMPTS or not any(m in stderr for m in _TRANSIENT):
                raise
            time.sleep(2**attempt)
            continue
        return result.stdout
    raise AssertionError("unreachable")


def fetch_pr(entry: Entry) -> dict:
    out = run_gh(
        "pr", "view", str(entry.number), "--repo", entry.repo,
        "--json", "state,headRefOid",
    )
    data = json.loads(out)
    return {"state": data.get("state", ""), "head": data.get("headRefOid", "")}


def gated_runs(entry: Entry, head: str) -> list[dict]:
    """Workflow runs on ``head`` that are waiting for someone to approve them."""
    out = run_gh(
        "api", "--paginate",
        f"repos/{entry.repo}/actions/runs?head_sha={head}&per_page={_RUNS_PER_PAGE}",
        "-q", '.workflow_runs[] | select(.conclusion == "action_required")'
              " | {id: .id, name: .name}",
    )
    runs: list[dict] = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            runs.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return runs


def approve_run(entry: Entry, run_id: int) -> bool:
    """Approve one gated run; a run already approved counts as success."""
    try:
        run_gh("api", "-X", "POST", f"repos/{entry.repo}/actions/runs/{run_id}/approve")
    except subprocess.CalledProcessError as exc:
        if any(marker in (exc.stderr or "") for marker in _ALREADY_APPROVED):
            return True
        raise
    return True


# ── per-PR decision ─────────────────────────────────────────────────


def decide(entry: Entry, dry_run: bool) -> Outcome:
    try:
        info = fetch_pr(entry)
    except (subprocess.CalledProcessError, json.JSONDecodeError, RuntimeError) as exc:
        return Outcome(entry, "error", _error_text(exc))

    if info["state"] != "OPEN":
        return Outcome(entry, "dropped", info["state"])

    try:
        runs = gated_runs(entry, info["head"])
    except (subprocess.CalledProcessError, RuntimeError) as exc:
        return Outcome(entry, "error", _error_text(exc))
    if not runs:
        return Outcome(entry, "clean")

    if dry_run:
        return Outcome(entry, "triggered", approved=len(runs))

    approved = 0
    for run in runs:
        try:
            approve_run(entry, int(run["id"]))
        except (subprocess.CalledProcessError, RuntimeError, KeyError, ValueError) as exc:
            return Outcome(entry, "error", _error_text(exc), approved=approved)
        approved += 1
    return Outcome(entry, "triggered", approved=approved)


# ── batch pass ──────────────────────────────────────────────────────


def run(queue: Path, dry_run: bool = False) -> list[Outcome]:
    entries = read_entries(queue)
    if not entries:
        return []

    with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
        outcomes = list(pool.map(lambda entry: decide(entry, dry_run), entries))
    if not dry_run:
        rewrite_queue(queue, {o.entry.key for o in outcomes if o.kind != "error"})
    return outcomes


def rewrite_queue(path: Path, settled: set[tuple[str, int]]) -> None:
    """Drop the lines this pass settled; keep the rest for another run."""
    kept = [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if (entry := parse_entry(line)) is None or entry.key not in settled
    ]
    # Nothing left to act on: comments and blank lines alone mean a clean queue,
    # so start from an empty file rather than leaving decoration behind.
    if all(parse_entry(line) is None for line in kept):
        kept = []
    _write_atomic(path, "".join(f"{line}\n" for line in kept))


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


# ── report ──────────────────────────────────────────────────────────


def render(outcomes: list[Outcome], dry_run: bool) -> list[str]:
    prefix = "would " if dry_run else ""
    rows: list[str] = []
    for outcome in outcomes:
        kind = outcome.kind
        if kind == "triggered":
            message = f"{prefix}approve {outcome.approved} gated run(s)"
        elif kind == "clean":
            message = "no gated runs (CI already started)"
        elif kind == "dropped":
            message = f"{prefix}drop ({outcome.detail} PR)"
        else:
            message = f"ERROR: {outcome.detail}"
        rows.append(f"#{outcome.entry.number:<7} {kind:<9} {message}")
    return rows


def summarize(outcomes: list[Outcome]) -> str:
    counts = Counter(outcome.kind for outcome in outcomes)
    parts = [f"{counts[kind]} {kind}" for kind in KINDS if counts[kind]]
    line = f"summary: {len(outcomes)} PR(s) checked — {', '.join(parts)}"
    if counts["error"]:
        line += f"; {counts['error']} line(s) kept for retry"
    return line


def _error_text(exc: Exception) -> str:
    text = str(exc)
    if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
        text = exc.stderr.strip().splitlines()[-1]
    text = " ".join(text.split()) or exc.__class__.__name__
    return text if len(text) <= 160 else text[:157] + "..."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Start CI for every PR in agent_space/pr_needs_trigger_ci.txt."
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="report decisions without approving runs or touching the file",
    )
    args = parser.parse_args(argv)

    queue = DEFAULT_DIR / QUEUE_REL
    outcomes = run(queue, dry_run=args.dry_run)
    if not outcomes:
        print(f"nothing to do: no PR URLs in {queue}")
        return 0

    for row in render(outcomes, args.dry_run):
        print(row)
    print(summarize(outcomes))
    return 1 if any(outcome.kind == "error" for outcome in outcomes) else 0


if __name__ == "__main__":
    raise SystemExit(main())
