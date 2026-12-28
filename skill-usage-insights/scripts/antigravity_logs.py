"""Read Antigravity conversation logs and metadata.

Antigravity stores each conversation's log under
`<app-data>/brain/<conversation-id>/.system_generated/logs/transcript_full.jsonl`
(falling back to `transcript.jsonl`), where `<app-data>` is typically
`~/.gemini/antigravity`, `~/.gemini/antigravity-cli`, or `~/.gemini/antigravity-ide`.

Workspace URIs, run status, and parent-child links live in
`<app-data>/conversation_summaries.db` (read-only) and per-parent
`.system_generated/subagents/<child-id>.json` files. Stdlib only.
"""

import json
import os
import sqlite3
from pathlib import Path
from urllib.parse import unquote, urlparse

APP_DIR_NAMES = ("antigravity", "antigravity-cli", "antigravity-ide")


def gemini_home():
    return Path(os.environ.get("ANTIGRAVITY_HOME") or os.path.expanduser("~/.gemini")).expanduser()


def app_roots(root=None):
    """App-data directories to scan, each holding a `brain/` directory."""
    if root is not None:
        base = Path(root).expanduser()
        if base.name == "brain":
            return [base.parent]
        return [base]
    home = gemini_home()
    if (home / "brain").is_dir():
        return [home]
    return [home / name for name in APP_DIR_NAMES if (home / name / "brain").is_dir()]


def uri_to_path(uri):
    if not uri:
        return None
    text = str(uri)
    if text.startswith("file://"):
        parsed = urlparse(text)
        return unquote(parsed.path) or None
    return text


def transcript_path(conv_dir):
    logs = conv_dir / ".system_generated" / "logs"
    for name in ("transcript_full.jsonl", "transcript.jsonl"):
        path = logs / name
        if path.is_file():
            return path
    return None


def session_entries(root=None, since=0.0):
    """List `(app_root, conv_id, transcript_path)` dicts newest first."""
    found = []
    for app_root in app_roots(root):
        brain = app_root / "brain"
        if not brain.is_dir():
            continue
        for conv_dir in brain.iterdir():
            if not conv_dir.is_dir():
                continue
            path = transcript_path(conv_dir)
            if path is None:
                continue
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if mtime < since:
                continue
            found.append({
                "app_root": app_root,
                "session_id": conv_dir.name,
                "conv_dir": conv_dir,
                "path": path,
                "mtime": mtime,
            })
    found.sort(key=lambda item: item["mtime"], reverse=True)
    return found


def load_summaries(app_root):
    """Read `conversation_summaries.db` read-only; returns `{conv_id: metadata}`."""
    db_path = Path(app_root) / "conversation_summaries.db"
    if not db_path.is_file():
        return {}
    meta = {}
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
        try:
            rows = conn.execute(
                "SELECT conversation_id, workspace_uris, parent_conversation_id, "
                "spawner_conversation_id, nesting_depth, status "
                "FROM conversation_summaries"
            ).fetchall()
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return {}
    for cid, raw_uris, parent_id, spawner_id, depth, status in rows:
        uris = []
        if raw_uris:
            try:
                parsed = json.loads(raw_uris)
                if isinstance(parsed, list):
                    uris = [str(u) for u in parsed]
            except ValueError:
                uris = []
        cwd = uri_to_path(uris[0]) if uris else None
        meta[str(cid)] = {
            "cwd": cwd,
            "workspace_uris": uris,
            "parent_id": str(parent_id or spawner_id or "") or None,
            "nesting_depth": int(depth or 0),
            "status": str(status or ""),
        }
    return meta


def load_subagent_links(conv_dir):
    """Read `<parent>/.system_generated/subagents/*.json` for child links."""
    folder = Path(conv_dir) / ".system_generated" / "subagents"
    if not folder.is_dir():
        return {}
    links = {}
    for path in folder.glob("*.json"):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict):
            continue
        child_id = str(doc.get("conversationId") or path.stem)
        uris = doc.get("workspaceUris") or []
        desc = doc.get("subagentDescriptor") if isinstance(doc.get("subagentDescriptor"), dict) else {}
        links[child_id] = {
            "spawn_step": doc.get("spawnStepIndex"),
            "cwd": uri_to_path(uris[0]) if uris else None,
            "type_name": desc.get("typeName"),
            "role": desc.get("role"),
        }
    return links
