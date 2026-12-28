import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

SKILL_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_DIR / "scripts"))
sys.path.insert(0, str(SKILL_DIR / "hooks"))

import usage_lib  # noqa: E402

COLLECT = SKILL_DIR / "hooks" / "collect_antigravity.py"
PARENT = "11111111-1111-1111-1111-111111111111"
CHILD = "22222222-2222-2222-2222-222222222222"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def append_jsonl(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry) + "\n")


def init_db(app_root, rows):
    db_path = app_root / "conversation_summaries.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE conversation_summaries ("
        "conversation_id text PRIMARY KEY, workspace_uris text, "
        "parent_conversation_id text, spawner_conversation_id text, "
        "nesting_depth integer, status text)"
    )
    conn.executemany("INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "skills"
    write(root / ".gitignore", "/*\n!/.gitignore\n!/teach/\n!/wiki/\n!/diagram/\n")
    write(
        root / "teach" / "SKILL.md",
        "---\nname: teach\ndescription: Teach concepts.\n---\n\n"
        "**REQUIRED SUB-SKILL:** `wiki`.\n",
    )
    write(root / "teach" / "scripts" / "note.py", "print('ok')\n")
    write(root / "wiki" / "SKILL.md", "---\nname: wiki\ndescription: Repo internals.\n---\n")
    write(root / "diagram" / "SKILL.md", "---\nname: diagram\ndescription: Draw diagrams.\n---\n")
    return root


def run_collect(repo, home, data, *extra):
    env = dict(os.environ, SKILL_USAGE_ROOT=str(repo), SKILL_USAGE_DATA_DIR=str(data), ANTIGRAVITY_HOME=str(home))
    return subprocess.run([sys.executable, str(COLLECT), *extra], capture_output=True, text=True, env=env, timeout=60)


def all_records(data):
    out = []
    for path in sorted((data / "sessions").glob("*.jsonl")):
        out.extend(json.loads(line) for line in path.read_text().splitlines())
    return out


def analyze_repo(repo, data):
    import analyze

    now = time.time()
    return analyze.analyze(list(usage_lib.read_records(data)), usage_lib.Catalog(repo), now - 86400, now + 60)


def conv_log(home, sid, app="antigravity"):
    return home / app / "brain" / sid / ".system_generated" / "logs" / "transcript_full.jsonl"


def test_collect_attributes_tokens_load_slash_and_edges(repo, tmp_path):
    home, data, project = tmp_path / "gemini", tmp_path / "data", tmp_path / "project"
    app_root = home / "antigravity"
    init_db(app_root, [(PARENT, json.dumps([f"file://{project}"]), "", "", 0, "CASCADE_RUN_STATUS_IDLE")])
    append_jsonl(conv_log(home, PARENT), [
        {
            "step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "status": "DONE",
            "created_at": "2026-12-28T03:00:00Z",
            "content": (
                "<USER_REQUEST>\nAbout /teach dispatch\n</USER_REQUEST>\n"
                "<ADDITIONAL_METADATA>\n"
                f'<SKILL>The user requested you read and use the "teach" skill. The path to the skill file is:\n{repo}/teach/SKILL.md</SKILL>\n'
                "</ADDITIONAL_METADATA>"
            ),
        },
        {
            "step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE",
            "created_at": "2026-12-28T03:00:01Z", "model": "gemini-test",
            "input_tokens": 1000, "cache_read_tokens": 500, "output_tokens": 50,
            "tool_calls": [{"name": "read_file", "args": {"Path": str(repo / "wiki" / "SKILL.md")}}],
        },
        {
            "step_index": 2, "source": "MODEL", "type": "GENERIC", "status": "DONE",
            "created_at": "2026-12-28T03:00:02Z", "content": "ok",
        },
        {
            "step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE",
            "created_at": "2026-12-28T03:00:03Z", "model": "gemini-test",
            "input_tokens": 400, "cache_read_tokens": 1550, "output_tokens": 100,
            "tool_calls": [{"name": "run_command", "args": {"CommandLine": f"python3 {repo}/teach/scripts/note.py"}}],
        },
        {
            "step_index": 4, "source": "MODEL", "type": "GENERIC", "status": "DONE", "exit_code": 1,
            "created_at": "2026-12-28T03:00:04Z", "content": "Command exited with code 1.\n\nCommand output:\nboom\n",
        },
        {
            "step_index": 5, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE",
            "created_at": "2026-12-28T03:00:05Z", "model": "gemini-test",
            "input_tokens": 200, "cache_read_tokens": 2050, "output_tokens": 40,
            "tool_calls": [],
        },
    ])

    done = run_collect(repo, home, data, "--json")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["collected"] == 1

    recs = all_records(data)
    res = [r for r in recs if r["kind"] == "resource" and r["op"] == "exec"]
    assert len(res) == 1 and res[0]["ok"] is False and "boom" in res[0]["error"]
    assert any(r["kind"] == "turn_end" and r["prompt_id"] == "s0" for r in recs)

    summary = analyze_repo(repo, data)
    teach, wiki = summary["skills"]["teach"], summary["skills"]["wiki"]
    assert teach["runs"] == 1 and teach["via"] == {"user": 1}
    assert wiki["runs"] == 1 and wiki["via"] == {"read": 1}
    assert teach["tokens_sum"] == (1000 + 500 + 50) + (400 + 1550 + 100) + (200 + 2050 + 40)
    assert wiki["tokens_sum"] == (400 + 1550 + 100) + (200 + 2050 + 40)
    assert wiki["load_median"] == (400 + 1550) - (1000 + 500 + 50)
    edge = next(e for e in summary["edges"] if e["parent"] == "teach" and e["child"] == "wiki")
    assert (edge["parent_runs"], edge["same_turn"]) == (1, 1)


def test_incremental_append_pairs_split_tool_call_and_skips_unchanged(repo, tmp_path):
    home, data, project = tmp_path / "gemini", tmp_path / "data", tmp_path / "project"
    app_root = home / "antigravity"
    init_db(app_root, [(PARENT, json.dumps([f"file://{project}"]), "", "", 0, "CASCADE_RUN_STATUS_RUNNING")])
    log = conv_log(home, PARENT)
    append_jsonl(log, [
        {
            "step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "status": "DONE",
            "created_at": "2026-12-28T03:00:00Z", "content": "<USER_REQUEST>run script</USER_REQUEST>",
        },
        {
            "step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE",
            "created_at": "2026-12-28T03:00:01Z", "model": "gemini-test",
            "input_tokens": 500, "cache_read_tokens": 0, "output_tokens": 20,
            "tool_calls": [{"name": "run_command", "args": {"CommandLine": f"python3 {repo}/teach/scripts/note.py"}}],
        },
    ])

    first = json.loads(run_collect(repo, home, data, "--json").stdout)
    assert first["collected"] == 1
    before = len(all_records(data))

    again = json.loads(run_collect(repo, home, data, "--json").stdout)
    assert again["collected"] == 0 and again["records"] == 0
    assert len(all_records(data)) == before

    append_jsonl(log, [
        {
            "step_index": 2, "source": "MODEL", "type": "GENERIC", "status": "RUNNING",
            "created_at": "2026-12-28T03:00:02Z", "content": "background",
        },
        {
            "step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE",
            "created_at": "2026-12-28T03:00:03Z", "model": "gemini-test",
            "input_tokens": 100, "cache_read_tokens": 520, "output_tokens": 10,
            "tool_calls": [],
        },
    ])
    grown = json.loads(run_collect(repo, home, data, "--json").stdout)
    assert grown["collected"] == 1
    res = [r for r in all_records(data) if r["kind"] == "resource"]
    assert len(res) == 1 and res[0]["ok"] is None and res[0]["tool_use_id"] == "step-2"


def test_subagent_tokens_join_parent_without_duplicate_prompt(repo, tmp_path):
    home, data, project = tmp_path / "gemini", tmp_path / "data", tmp_path / "project"
    app_root = home / "antigravity"
    init_db(app_root, [
        (PARENT, json.dumps([f"file://{project}"]), "", "", 0, "CASCADE_RUN_STATUS_IDLE"),
        (CHILD, json.dumps([f"file://{project}"]), PARENT, PARENT, 1, "CASCADE_RUN_STATUS_IDLE"),
    ])
    write(
        home / "antigravity" / "brain" / PARENT / ".system_generated" / "subagents" / f"{CHILD}.json",
        json.dumps({
            "conversationId": CHILD, "spawnStepIndex": 2,
            "subagentDescriptor": {"typeName": "self", "role": "Helper"},
            "workspaceUris": [f"file://{project}"],
        }),
    )
    append_jsonl(conv_log(home, PARENT), [
        {
            "step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "status": "DONE",
            "created_at": "2026-12-28T03:00:00Z",
            "content": (
                "<USER_REQUEST>use teach</USER_REQUEST>"
                f'<SKILL>The user requested you read and use the "teach" skill. The path to the skill file is:\n{repo}/teach/SKILL.md</SKILL>'
            ),
        },
        {
            "step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE",
            "created_at": "2026-12-28T03:00:01Z", "model": "gemini-test",
            "input_tokens": 1000, "cache_read_tokens": 0, "output_tokens": 30,
            "tool_calls": [{"name": "invoke_subagent", "args": {"TypeName": "self", "Role": "Helper"}}],
        },
        {
            "step_index": 2, "source": "MODEL", "type": "GENERIC", "status": "DONE",
            "created_at": "2026-12-28T03:00:02Z",
            "content": f'Created the following subagent:\n{{\n  "conversationId": "{CHILD}"\n}}',
        },
    ])
    append_jsonl(conv_log(home, CHILD), [
        {
            "step_index": 0, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "status": "DONE",
            "created_at": "2026-12-28T03:00:03Z", "content": "delegate prompt",
        },
        {
            "step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE",
            "created_at": "2026-12-28T03:00:04Z", "model": "gemini-test",
            "input_tokens": 300, "cache_read_tokens": 0, "output_tokens": 20, "tool_calls": [],
        },
    ])

    run_collect(repo, home, data, "--json")
    recs = all_records(data)
    assert len([r for r in recs if r["kind"] == "prompt"]) == 1
    assert any(r["kind"] == "agent_link" and r["session_id"] == PARENT and r["child_agent_id"] == CHILD for r in recs)

    summary = analyze_repo(repo, data)
    teach = summary["skills"]["teach"]
    assert summary["totals"]["approx_subagents"] == 0
    assert teach["subagents"] == 1
    assert teach["tokens_sum"] == (1000 + 30) + (300 + 20)


def test_authoring_reads_and_error_status_and_cli_status(repo, tmp_path):
    home, data = tmp_path / "gemini", tmp_path / "data"
    assert run_collect(repo, home, data, "--status").returncode == 1

    app_root = home / "antigravity-cli"
    init_db(app_root, [(PARENT, json.dumps([f"file://{repo}"]), "", "", 0, "CASCADE_RUN_STATUS_IDLE")])
    append_jsonl(conv_log(home, PARENT, app="antigravity-cli"), [
        {
            "step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "status": "DONE",
            "created_at": "2026-12-28T03:00:00Z", "content": "<USER_REQUEST>edit repo</USER_REQUEST>",
        },
        {
            "step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE",
            "created_at": "2026-12-28T03:00:01Z", "model": "gemini-test",
            "input_tokens": 200, "cache_read_tokens": 0, "output_tokens": 10,
            "tool_calls": [
                {"name": "read_file", "args": {"Path": str(repo / "diagram" / "SKILL.md")}},
                {"name": "edit_file", "args": {"Path": str(repo / "diagram" / "SKILL.md")}},
            ],
        },
        {
            "step_index": 2, "source": "MODEL", "type": "GENERIC", "status": "DONE",
            "created_at": "2026-12-28T03:00:02Z", "content": "ok",
        },
        {
            "step_index": 3, "source": "MODEL", "type": "GENERIC", "status": "ERROR",
            "created_at": "2026-12-28T03:00:03Z",
            "content": "Encountered error in step execution: target not found",
        },
    ])

    before = run_collect(repo, home, data, "--status", "--json")
    assert before.returncode == 0
    assert json.loads(before.stdout)["uncollected"] == 1

    run_collect(repo, home, data, "--json")
    after = json.loads(run_collect(repo, home, data, "--status", "--json").stdout)
    assert after["uncollected"] == 0 and after["collected_files"] == 1

    recs = all_records(data)
    edits = [r for r in recs if r["kind"] == "resource" and r["op"] == "edit"]
    assert len(edits) == 1 and edits[0]["ok"] is False and "target not found" in edits[0]["error"]

    summary = analyze_repo(repo, data)
    assert summary["skills"]["diagram"]["runs"] == 0
    assert summary["authoring"]["reads"] == {"diagram": 1}
