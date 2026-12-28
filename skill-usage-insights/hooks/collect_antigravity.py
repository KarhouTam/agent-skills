"""Antigravity conversation-log collector for skill-usage-insights.

Antigravity writes each conversation as append-only JSONL at
`<app-data>/brain/<conv-id>/.system_generated/logs/transcript_full.jsonl`
(falling back to `transcript.jsonl`), with per-step token counts, model names,
parsed tool calls, and exit codes. Unlike Claude Code and Codex, no hooks are
installed — Antigravity hooks run synchronously and block the agent loop.

    python3 collect_antigravity.py              # collect new lines incrementally
    python3 collect_antigravity.py --status     # report what is collectible
    python3 collect_antigravity.py --since 30d  # filter by transcript mtime
    python3 collect_antigravity.py --json       # machine-readable output
"""

import argparse
import json
import os
import re
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import antigravity_logs as agy_logs  # noqa: E402
import usage_lib as lib  # noqa: E402

FILE_TOOLS = {"read_file": "read", "write_file": "edit", "edit_file": "edit"}
SHELL_TOOLS = {"run_command"}
SUBAGENT_TOOL = "invoke_subagent"
USER_REQUEST = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.S)
SKILL_TAG = re.compile(r'<SKILL>.*?"([^"]+)".*?path to the skill file is:\s*([^\s<]+).*?</SKILL>', re.S)
CONVERSATION_ID = re.compile(r'"conversationId"\s*:\s*"([^"]+)"')
ERROR_PREFIX = "Encountered error in step execution:"
ERROR_LOG_LIMIT = 1_000_000
WINDOW = {"h": 3600, "d": 86400, "w": 604800}


def preview(text):
    text = " ".join(str(text or "").split())
    return text[: lib.PROMPT_CHARS] if lib.PROMPT_CHARS > 0 else ""


def under_root(path):
    if not path:
        return False
    try:
        Path(os.path.realpath(path)).relative_to(lib.ROOT)
        return True
    except (ValueError, OSError, TypeError):
        return False


def new_cursor():
    return {
        "offset": 0,
        "started": False,
        "linked": False,
        "turn": None,
        "turn_ts": None,
        "ended_turn": None,
        "model": None,
        "stack": [],
        "pending": [],
        "prev": None,
        "pending_calls": [],
        "has_final_reply": False,
    }


def _first_error_line(content, fallback=None):
    text = str(content or "")
    if ERROR_PREFIX in text:
        after = text.split(ERROR_PREFIX, 1)[1].strip()
        if after:
            return after.splitlines()[0].strip()[:300]
    if "Command output:" in text:
        after = text.split("Command output:", 1)[1].strip()
        for line in after.splitlines():
            stripped = line.strip()
            if stripped:
                return stripped[:300]
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("Created At:", "Completed At:", "Command exited with code")):
            continue
        return stripped[:300]
    return fallback


def _tool_outcome(entry):
    status = str(entry.get("status") or "")
    exit_code = entry.get("exit_code")
    content = entry.get("content")
    if status == "ERROR":
        return False, _first_error_line(content, "error")
    if isinstance(exit_code, int):
        if exit_code == 0:
            return True, None
        return False, _first_error_line(content, f"exit code {exit_code}")
    if status == "RUNNING":
        return None, None
    return True, None


def _user_request_text(content):
    text = str(content or "")
    match = USER_REQUEST.search(text)
    return match.group(1).strip() if match else text.strip()


def _parent_turn_index(path):
    """Map `step_index -> turn_id` and `child_id -> (spawn_step, turn_id)` for one parent log."""
    step_turn = {}
    spawned = {}
    turn = None
    pending_subagents = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for raw in handle:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    entry = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                idx = entry.get("step_index")
                kind = entry.get("type")
                if kind == "USER_INPUT":
                    turn = f"s{idx}"
                    pending_subagents = []
                if idx is not None and turn is not None:
                    step_turn[idx] = turn
                if kind == "PLANNER_RESPONSE":
                    calls = entry.get("tool_calls") or []
                    pending_subagents = [c.get("name") == SUBAGENT_TOOL for c in calls if isinstance(c, dict)]
                elif kind == "GENERIC" and pending_subagents:
                    is_sub = pending_subagents.pop(0)
                    if is_sub and turn is not None:
                        match = CONVERSATION_ID.search(str(entry.get("content") or ""))
                        if match:
                            spawned[match.group(1)] = (idx, turn)
    except OSError:
        return step_turn, spawned
    return step_turn, spawned


def _build_links(entries, summaries_by_root):
    """Resolve `child_id -> (parent_id, tool_use_id, parent_turn_id, meta)` across discovered sessions."""
    by_id = {item["session_id"]: item for item in entries}
    subagent_files = {}
    parent_hint = {}
    for item in entries:
        sid = item["session_id"]
        sub_links = agy_logs.load_subagent_links(item["conv_dir"])
        if sub_links:
            subagent_files[sid] = sub_links
            for child_id in sub_links:
                parent_hint.setdefault(child_id, sid)
        meta = summaries_by_root.get(item["app_root"], {}).get(sid) or {}
        if meta.get("parent_id"):
            parent_hint[sid] = meta["parent_id"]

    parents_needed = set(parent_hint.values()) | set(subagent_files.keys())
    turn_maps = {}
    spawn_maps = {}
    for pid in parents_needed:
        parent_entry = by_id.get(pid)
        if parent_entry is None:
            continue
        turn_maps[pid], spawn_maps[pid] = _parent_turn_index(parent_entry["path"])

    links = {}
    all_children = set(parent_hint.keys())
    for pid, spawned in spawn_maps.items():
        for child_id in spawned:
            parent_hint.setdefault(child_id, pid)
            all_children.add(child_id)

    for child_id in all_children:
        pid = parent_hint.get(child_id)
        if not pid:
            continue
        sub_meta = (subagent_files.get(pid) or {}).get(child_id) or {}
        spawn_step = sub_meta.get("spawn_step")
        parent_turn = None
        if spawn_step is not None:
            parent_turn = (turn_maps.get(pid) or {}).get(spawn_step)
            if parent_turn is None:
                parent_turn = (turn_maps.get(pid) or {}).get(spawn_step - 1)
        if child_id in (spawn_maps.get(pid) or {}):
            found_step, found_turn = spawn_maps[pid][child_id]
            spawn_step = spawn_step if spawn_step is not None else found_step
            parent_turn = parent_turn or found_turn
        tool_use_id = f"step-{spawn_step}" if spawn_step is not None else None
        links[child_id] = (pid, tool_use_id, parent_turn, sub_meta)
    return links


class Cursors:
    def __init__(self, base):
        self.path = base / "state" / "antigravity.json"

    def load(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def save(self, cursors):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cursors, sort_keys=True), encoding="utf-8")
        tmp.replace(self.path)


def _skill_record(kind, session_id, ts, prompt_id, skill, catalog, via, tool_use_id=None):
    record = {
        "kind": kind,
        "ts": ts,
        "session_id": session_id,
        "prompt_id": prompt_id,
        "skill": skill,
        "via": via,
        "tool_use_id": tool_use_id,
    }
    if kind == "activation":
        record["tier"] = catalog.tier(skill)
    if skill in catalog.skills:
        record["hash"] = catalog.skills[skill]["hash"]
    return record


def parse_session(entry, cursor, catalog, meta, link):
    """Parse appended complete lines of one transcript. Returns `(by_session_records, cursor, changed)`."""
    path = entry["path"]
    session_id = entry["session_id"]
    cursor = dict(cursor) if cursor else new_cursor()
    for key, value in new_cursor().items():
        cursor.setdefault(key, value)

    try:
        size = path.stat().st_size
    except OSError:
        return {}, cursor, False
    if size < cursor["offset"]:
        cursor = new_cursor()

    is_idle = meta.get("status") == "CASCADE_RUN_STATUS_IDLE"
    has_new_bytes = size > cursor["offset"]
    needs_idle_end = (
        is_idle and cursor["turn"] and cursor["has_final_reply"] and cursor["ended_turn"] != cursor["turn"]
    )
    if not has_new_bytes and not needs_idle_end:
        return {}, cursor, False

    parent_id, parent_tool_id, parent_turn, sub_meta = link if link else (None, None, None, {})
    is_subagent = bool(link) or int(meta.get("nesting_depth") or 0) > 0
    scope = session_id if is_subagent else "main"
    usage_session = parent_id if (is_subagent and parent_id) else session_id
    cwd = meta.get("cwd") or sub_meta.get("cwd") or ""
    authoring = under_root(cwd)
    project = Path(cwd).name if cwd else "?"

    emitted = {}  # target_session_id -> [records]

    def emit(target_session, record):
        emitted.setdefault(target_session, []).append(record)

    blob = b""
    if has_new_bytes:
        with open(path, "rb") as handle:
            handle.seek(cursor["offset"])
            blob = handle.read()
        end = blob.rfind(b"\n")
        if end == -1 and not needs_idle_end:
            return {}, cursor, False
        if end != -1:
            cursor["offset"] += end + 1
            blob = blob[:end]
        else:
            blob = b""

    lines = blob.split(b"\n") if blob else []
    parsed_events = []
    for raw in lines:
        if not raw.strip():
            continue
        try:
            event = json.loads(raw)
        except ValueError:
            continue
        if isinstance(event, dict):
            parsed_events.append(event)

    first_ts = (parsed_events[0].get("created_at") if parsed_events else None) or lib.now_iso()
    if not cursor["started"]:
        first_model = next((e.get("model") for e in parsed_events if e.get("model")), None)
        emit(session_id, {
            "kind": "session_start",
            "ts": first_ts,
            "session_id": session_id,
            "source": "antigravity",
            "model": first_model,
            "cwd": cwd,
            "project": project,
            "authoring": authoring,
            "origin": "subagent" if is_subagent else "main",
        })
        cursor["started"] = True
    if is_subagent and parent_id and parent_tool_id and not cursor["linked"]:
        emit(parent_id, {
            "kind": "agent_link",
            "ts": first_ts,
            "session_id": parent_id,
            "tool_use_id": parent_tool_id,
            "child_agent_id": session_id,
        })
        cursor["linked"] = True

    chunks = {}

    def turn_id_for_record():
        return (parent_turn or cursor["turn"]) if is_subagent else cursor["turn"]

    def chunk(model, ts):
        prompt_id = turn_id_for_record()
        key = (prompt_id, tuple(cursor["stack"]), model)
        if key not in chunks:
            record = {
                "kind": "usage",
                "ts": ts,
                "session_id": usage_session,
                "scope": scope,
                "prompt_id": prompt_id,
                "turn_ts": cursor["turn_ts"] or ts,
                "skills": list(cursor["stack"]),
                "model": model,
                "calls": 0,
                "input": 0,
                "cache_creation": 0,
                "cache_read": 0,
                "output": 0,
            }
            if is_subagent and parent_turn:
                record["parent_prompt_id"] = parent_turn
            chunks[key] = record
        return chunks[key]

    for event in parsed_events:
        kind = event.get("type")
        ts = event.get("created_at") or lib.now_iso()
        idx = event.get("step_index")

        if kind == "USER_INPUT":
            if cursor["turn"] and cursor["has_final_reply"] and cursor["ended_turn"] != cursor["turn"]:
                emit(session_id, {
                    "kind": "turn_end",
                    "ts": ts,
                    "session_id": session_id,
                    "prompt_id": turn_id_for_record(),
                })
                cursor["ended_turn"] = cursor["turn"]
            cursor["turn"] = f"s{idx}"
            cursor["turn_ts"] = ts
            cursor["stack"] = []
            cursor["pending"] = []
            cursor["prev"] = None
            cursor["pending_calls"] = []
            cursor["has_final_reply"] = False
            if is_subagent:
                continue
            content = event.get("content") or ""
            req = _user_request_text(content)
            stripped = req.lstrip()
            slash = stripped[1:].split(None, 1)[0] if stripped.startswith("/") and len(stripped) > 1 else None
            emit(session_id, {
                "kind": "prompt",
                "ts": ts,
                "session_id": session_id,
                "prompt_id": cursor["turn"],
                "preview": preview(req),
                "chars": len(req),
                "slash": slash,
            })
            for name, skill_path in SKILL_TAG.findall(str(content)):
                skill = (catalog.skill_for_path(skill_path)[0] if skill_path else None) or catalog.resolve(name)
                if not skill or skill in cursor["stack"]:
                    continue
                cursor["stack"].append(skill)
                emit(session_id, _skill_record("activation", session_id, ts, cursor["turn"], skill, catalog, "user"))
            continue

        if kind == "PLANNER_RESPONSE":
            if cursor["turn"] is None:
                cursor["turn"] = f"s{idx}"
                cursor["turn_ts"] = ts
            model = event.get("model") or cursor["model"]
            cursor["model"] = model
            input_tok = int(event.get("input_tokens") or 0)
            cache_read = int(event.get("cache_read_tokens") or 0)
            output_tok = int(event.get("output_tokens") or 0)
            context = input_tok + cache_read

            if cursor["prev"] is not None and cursor["pending"]:
                prev_ctx, prev_out, prev_tools = cursor["prev"]
                for skill, tool_use_id in cursor["pending"]:
                    emit(usage_session, {
                        "kind": "load",
                        "ts": ts,
                        "session_id": usage_session,
                        "scope": scope,
                        "prompt_id": turn_id_for_record(),
                        "skill": skill,
                        "tool_use_id": tool_use_id,
                        "tokens": max(0, context - prev_ctx - prev_out),
                        "clean": prev_tools <= 1,
                    })
            cursor["pending"] = []

            target = chunk(model, ts)
            target["calls"] += 1
            target["input"] += input_tok
            target["cache_read"] += cache_read
            target["output"] += output_tok

            calls = [c for c in (event.get("tool_calls") or []) if isinstance(c, dict)]
            cursor["prev"] = [context, output_tok, len(calls)]
            cursor["has_final_reply"] = len(calls) == 0

            for offset, call in enumerate(calls):
                name = call.get("name")
                args = call.get("args") if isinstance(call.get("args"), dict) else {}
                result_step = (idx + 1 + offset) if isinstance(idx, int) else None
                tool_use_id = f"step-{result_step}" if result_step is not None else None
                cursor["pending_calls"].append({
                    "name": name,
                    "args": args,
                    "tool_use_id": tool_use_id,
                    "ts": ts,
                })
                if name == "read_file":
                    skill, rel = catalog.skill_for_path(args.get("Path") or "")
                    if skill and rel == "SKILL.md" and skill not in cursor["stack"]:
                        cursor["stack"].append(skill)
                        emit(usage_session, _skill_record(
                            "t_activation", usage_session, ts, turn_id_for_record(),
                            skill, catalog, "read", tool_use_id,
                        ))
                        cursor["pending"].append([skill, tool_use_id])
                elif name == SUBAGENT_TOOL:
                    emit(usage_session, {
                        "kind": "spawn",
                        "ts": ts,
                        "session_id": usage_session,
                        "scope": scope,
                        "prompt_id": turn_id_for_record(),
                        "tool_use_id": tool_use_id,
                        "skills": list(cursor["stack"]),
                        "subagent_type": args.get("TypeName") or args.get("Role"),
                    })
            continue

        if kind == "GENERIC" and cursor["pending_calls"]:
            call = cursor["pending_calls"].pop(0)
            name, args = call["name"], call["args"]
            tool_use_id = f"step-{idx}" if isinstance(idx, int) else call["tool_use_id"]
            ok, error = _tool_outcome(event)
            if name in FILE_TOOLS:
                op = FILE_TOOLS[name]
                paths = [args.get("Path")] if args.get("Path") else []
            elif name in SHELL_TOOLS:
                op = "exec"
                paths = lib.paths_in_command(str(args.get("CommandLine") or ""), cwd or None)
            else:
                continue
            for file_path in paths:
                skill, rel = catalog.skill_for_path(file_path)
                if not skill:
                    continue
                emit(session_id, {
                    "kind": "resource",
                    "ts": ts,
                    "session_id": session_id,
                    "prompt_id": turn_id_for_record(),
                    "skill": skill,
                    "file": rel,
                    "op": op,
                    "ok": ok,
                    "error": error,
                    "tool_use_id": tool_use_id,
                })

    for record in chunks.values():
        if record["calls"]:
            emit(usage_session, record)

    if is_idle and cursor["turn"] and cursor["has_final_reply"] and cursor["ended_turn"] != cursor["turn"]:
        emit(session_id, {
            "kind": "turn_end",
            "ts": (parsed_events[-1].get("created_at") if parsed_events else None) or lib.now_iso(),
            "session_id": session_id,
            "prompt_id": turn_id_for_record(),
        })
        cursor["ended_turn"] = cursor["turn"]

    return emitted, cursor, bool(emitted) or bool(parsed_events)


def collect(base, root=None, since=0.0, catalog=None, force=False):
    catalog = catalog or lib.Catalog()
    entries = agy_logs.session_entries(root, since)
    roots_seen = [str(p) for p in agy_logs.app_roots(root)]
    result = {
        "roots": roots_seen,
        "logs": len(entries),
        "collected": 0,
        "records": 0,
        "skipped": 0,
        "errors": [],
        "sessions": [],
    }
    if not entries:
        shown = ", ".join(roots_seen) if roots_seen else str(root or agy_logs.gemini_home())
        result["errors"].append(f"no Antigravity session logs under {shown}")
        return result

    summaries_by_root = {item["app_root"]: agy_logs.load_summaries(item["app_root"]) for item in entries}
    links = _build_links(entries, summaries_by_root)
    cursors = Cursors(base)
    seen = cursors.load()

    for item in entries:
        key = str(item["path"])
        sid = item["session_id"]
        meta = summaries_by_root.get(item["app_root"], {}).get(sid) or {}
        cursor = None if force else seen.get(key)
        try:
            emitted, new_state, changed = parse_session(item, cursor, catalog, meta, links.get(sid))
        except Exception:  # noqa: BLE001 - one bad log must not stop the rest
            result["errors"].append(f"{item['path']}: {traceback.format_exc().strip().splitlines()[-1][:200]}")
            continue
        seen[key] = new_state
        if not changed:
            result["skipped"] += 1
            continue
        count = 0
        for target_session, records in emitted.items():
            lib.append(base, target_session, records)
            count += len(records)
        result["collected"] += 1
        result["records"] += count
        cwd = meta.get("cwd") or (links[sid][3].get("cwd") if sid in links else None)
        result["sessions"].append({
            "session": sid,
            "records": count,
            "project": Path(cwd).name if cwd else "?",
            "origin": "subagent" if sid in links else "main",
        })
    cursors.save(seen)
    return result


def status(base, root=None, since=0.0):
    entries = agy_logs.session_entries(root, since)
    roots = [str(p) for p in agy_logs.app_roots(root)]
    cursors = Cursors(base).load()
    uncollected = 0
    for item in entries:
        cursor = cursors.get(str(item["path"])) or {}
        try:
            size = item["path"].stat().st_size
        except OSError:
            continue
        if size > int(cursor.get("offset") or 0):
            uncollected += 1
    return {
        "roots": roots,
        "sessions_on_disk": len(entries),
        "uncollected": uncollected,
        "collected_files": len(list((base / "sessions").glob("*.jsonl"))) if (base / "sessions").is_dir() else 0,
    }


def log_error(base, message):
    if base is None:
        return
    path = base / "errors.log"
    try:
        if path.exists() and path.stat().st_size > ERROR_LOG_LIMIT:
            path.write_text("", encoding="utf-8")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"--- {lib.now_iso()} antigravity\n{message}\n")
    except OSError:
        pass


def parse_since(value, now=None):
    now = now or time.time()
    text = str(value).strip()
    if text in ("0", "all"):
        return 0.0
    if re.fullmatch(r"\d{9,}", text):
        return float(text)
    match = re.fullmatch(r"(\d+)([hdw])", text)
    if match:
        amount, unit = int(match.group(1)), match.group(2)
        return now - amount * WINDOW[unit]
    try:
        return time.mktime(time.strptime(text, "%Y-%m-%d"))
    except ValueError:
        raise SystemExit(f"--since wants 30d, 12h, 2w, YYYY-MM-DD or an epoch, not {value!r}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--since", default="0", help="only logs touched since: 30d, 12h, 2w or YYYY-MM-DD")
    parser.add_argument("--root", type=Path, default=None, help="Antigravity app-data or brain directory")
    parser.add_argument("--status", action="store_true", help="report what is collectible; write nothing")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)

    if os.environ.get("SKILL_USAGE_DISABLE"):
        print(json.dumps({"disabled": True}) if args.json else "collection disabled (SKILL_USAGE_DISABLE)")
        return 0
    base = lib.data_dir()
    if base is None:
        print("no writable data directory", file=sys.stderr)
        return 1
    since = parse_since(args.since)
    if args.status:
        report = status(base, args.root, since)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            shown = ", ".join(report["roots"]) or str(args.root or agy_logs.gemini_home())
            print(f"antigravity roots  {shown}")
            print(f"session logs       {report['sessions_on_disk']}")
            print(f"not yet collected  {report['uncollected']}")
        return 0 if report["sessions_on_disk"] else 1

    result = collect(base, args.root, since)
    for message in result["errors"]:
        log_error(base, message)
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print(f"{result['collected']}/{result['logs']} log(s) collected, {result['records']} record(s) appended, "
          f"{result['skipped']} already up to date")
    for message in result["errors"][:5]:
        print(f"  error: {message}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
