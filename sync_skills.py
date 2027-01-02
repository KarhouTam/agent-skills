"""Fetch the pinned public skills listed in skills.json into this directory.

Fetched skills are deliberately untracked; see .gitignore. Self-developed
skills are version-controlled and are never touched by this script. Local
adaptations of a public skill live in overlays/<skill>/ and are re-applied on
every run, so neither a refresh nor a plain sync discards them.

    python3 sync_skills.py --list          # show the manifest
    python3 sync_skills.py                 # install anything missing
    python3 sync_skills.py --force         # refresh to the pinned revisions
    python3 sync_skills.py --only handoff  # one skill (repeatable)
    python3 sync_skills.py --openviking    # force-enable OpenViking overlays
    python3 sync_skills.py --no-openviking # force-disable OpenViking overlays
"""

import argparse
import http.client
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "skills.json"
OVERLAYS = ROOT / "overlays"
OVERLAY_RULES = "overlay.json"
FEATURES_DIR = "features"
OPENVIKING_HEALTH_URL = "http://127.0.0.1:1933/health"
CODELOAD = "https://codeload.github.com/{repo}/tar.gz/{ref}"
TIMEOUT = 30
RETRIES = 3

_archives = {}


def download(repo, ref):
    """Download (and memoise) the tarball for a pinned repo revision."""
    key = (repo, ref)
    if key in _archives:
        return _archives[key]

    url = CODELOAD.format(repo=repo, ref=ref)
    for attempt in range(1, RETRIES + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "sync-skills"})
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                _archives[key] = response.read()
            return _archives[key]
        except (OSError, http.client.HTTPException) as exc:
            if attempt == RETRIES:
                raise RuntimeError(f"download failed for {repo}@{ref[:12]}: {exc}") from exc
            print(f"retry {attempt}/{RETRIES - 1} for {repo}: {exc}", file=sys.stderr, flush=True)
            time.sleep(attempt * 2)


def write_member(tar, member, dest, suffix):
    """Extract one archive member to dest/suffix, refusing to escape dest."""
    target = dest / suffix
    if not target.resolve().is_relative_to(dest.resolve()):
        raise RuntimeError(f"unsafe path in archive: {member.name}")

    if member.isdir():
        target.mkdir(parents=True, exist_ok=True)
    elif member.issym():
        link = member.linkname
        if os.path.isabs(link) or not (target.parent / link).resolve().is_relative_to(dest.resolve()):
            raise RuntimeError(f"unsafe symlink in archive: {member.name} -> {link}")
        target.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(link, target)
    elif member.isreg():
        target.parent.mkdir(parents=True, exist_ok=True)
        with tar.extractfile(member) as source, open(target, "wb") as handle:
            shutil.copyfileobj(source, handle)
        os.chmod(target, member.mode & 0o777)
    else:
        raise RuntimeError(f"unsupported archive member: {member.name}")


def extract(blob, src_path, dest):
    """Write the archive subtree at src_path into dest."""
    src_path = src_path.strip("/")
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        names = tar.getnames()
        if not names:
            raise RuntimeError("empty archive")
        top = names[0].split("/", 1)[0]

        found = False
        for member in tar.getmembers():
            parts = member.name.split("/")
            if parts[0] != top:
                continue
            rel = "/".join(parts[1:])
            if rel != src_path and not rel.startswith(src_path + "/"):
                continue
            suffix = rel[len(src_path):].lstrip("/")
            if not suffix:
                continue
            found = True
            write_member(tar, member, dest, suffix)
        if not found:
            raise RuntimeError(f"path not found in archive: {src_path}")


def write_interface(dest, interface):
    """Generate agents/openai.yaml when upstream ships none. Returns True if written."""
    if not interface:
        return False
    path = dest / "agents" / "openai.yaml"
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "interface:",
        f'  display_name: "{escape(interface["display_name"])}"',
        f'  short_description: "{escape(interface["short_description"])}"',
    ]
    if interface.get("allow_implicit_invocation") is False:
        lines += ["policy:", "  allow_implicit_invocation: false"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True


def escape(value):
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


def detect_openviking():
    """Return True when OpenViking appears configured, installed, or reachable locally."""
    if os.environ.get("OPENVIKING_URL"):
        return True
    home = Path.home()
    candidates = (
        home / ".openviking" / "ov.conf",
        home / ".openviking" / "ovcli.conf",
        home / ".gemini" / "config" / "plugins" / "openviking-memory",
    )
    if any(path.exists() for path in candidates):
        return True
    if shutil.which("ov") or shutil.which("openviking-server"):
        return True
    try:
        with urllib.request.urlopen(OPENVIKING_HEALTH_URL, timeout=1) as response:
            return response.status == 200
    except (OSError, http.client.HTTPException):
        return False


def insert_after(dest, rule, enabled=True):
    """Apply or revert one overlay.json insertAfter rule on dest, once."""
    if not isinstance(rule, dict) or {"file", "after", "text"} - set(rule):
        raise RuntimeError(f"overlay rule needs 'file', 'after', and 'text': {rule!r}")

    path = dest / rule["file"]
    text = path.read_text(encoding="utf-8")
    insertion = f"\n{rule['text']}"
    if not enabled:
        if insertion in text:
            path.write_text(text.replace(insertion, "", 1), encoding="utf-8")
            return f"{rule['file']} (removed {rule['when']})"
        return None
    if rule["text"] in text:
        return f"{rule['file']} (already applied)"
    if rule["after"] not in text:
        raise RuntimeError(f"overlay anchor missing in {rule['file']}: {rule['after']!r}")
    path.write_text(text.replace(rule["after"], f"{rule['after']}{insertion}", 1), encoding="utf-8")
    return rule["file"]


def replace_line(dest, rule):
    """Apply one overlay.json replaceLine rule to dest, once.

    Swaps one exact line (e.g. a frontmatter `description:`) for a new one —
    the edit that lets a public skill's trigger vocabulary track the prompts it
    actually sees. Same contract as insert_after: idempotent, loud on a missing
    anchor, so a reshaped upstream file surfaces instead of silently dropping
    the adaptation.
    """
    if not isinstance(rule, dict) or {"file", "find", "text"} - set(rule):
        raise RuntimeError(f"overlay rule needs 'file', 'find', and 'text': {rule!r}")

    path = dest / rule["file"]
    text = path.read_text(encoding="utf-8")
    if rule["text"] in text:
        return f"{rule['file']} (already applied)"
    if rule["find"] not in text:
        raise RuntimeError(f"overlay anchor missing in {rule['file']}: {rule['find']!r}")
    path.write_text(text.replace(rule["find"], rule["text"], 1), encoding="utf-8")
    return rule["file"]


def remove_line(dest, rule):
    """Apply one overlay.json removeLine rule to dest, once.

    Deletes one whole exact line — the edit that retires a harness or section
    this setup never uses. Absence of the line is the applied state, not an
    error: upstream may have already dropped it.
    """
    if not isinstance(rule, dict) or {"file", "find"} - set(rule):
        raise RuntimeError(f"overlay rule needs 'file' and 'find': {rule!r}")

    path = dest / rule["file"]
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [line for line in lines if line.rstrip("\n") != rule["find"]]
    if len(kept) == len(lines):
        return f"{rule['file']} (already applied)"
    path.write_text("".join(kept), encoding="utf-8")
    return rule["file"]


def remove_files(dest, rule):
    """Apply one overlay.json removeFiles rule: unlink the listed skill files.

    Retired references this setup does not use; a path already absent is a
    no-op, so every sync keeps them gone without complaining.
    """
    if not isinstance(rule, list):
        raise RuntimeError(f"removeFiles rule wants a list of paths: {rule!r}")
    removed = []
    for rel in rule:
        path = dest / rel
        if path.is_file():
            path.unlink()
            removed.append(str(rel))
    return removed


def apply_overlay(name, dest, features=frozenset()):
    """Re-apply this repo's tracked adaptations to a skill, freshly fetched or not.

    Files under overlays/<name>/ mirror the skill's own layout and are copied
    over it; overlays/<name>/features/<feature>/ files are copied when <feature>
    is enabled and removed when disabled. overlay.json rules may carry an
    optional `when` feature name. Returns the touched paths.
    """
    source = OVERLAYS / name
    if not source.is_dir():
        return []

    applied = []
    features_root = source / FEATURES_DIR
    for path in sorted(source.rglob("*")):
        if not path.is_file() or path.name == OVERLAY_RULES:
            continue
        if features_root in path.parents:
            continue
        target = dest / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        applied.append(str(path.relative_to(source)))

    if features_root.is_dir():
        for feature_dir in sorted(p for p in features_root.iterdir() if p.is_dir()):
            enabled = feature_dir.name in features
            for path in sorted(feature_dir.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(feature_dir)
                target = dest / rel
                if enabled:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.is_file() and target.read_bytes() == path.read_bytes():
                        applied.append(f"{rel} (already applied)")
                    else:
                        shutil.copyfile(path, target)
                        applied.append(str(rel))
                elif target.is_file():
                    target.unlink()
                    applied.append(f"{rel} (removed {feature_dir.name})")

    rules = source / OVERLAY_RULES
    if rules.is_file():
        parsed = json.loads(rules.read_text(encoding="utf-8"))
        for rule in parsed.get("replaceLine", []):
            when = rule.get("when")
            if when and when not in features:
                continue
            applied.append(replace_line(dest, rule))
        for rule in parsed.get("removeLine", []):
            when = rule.get("when")
            if when and when not in features:
                continue
            applied.append(remove_line(dest, rule))
        for rule in parsed.get("insertAfter", []):
            when = rule.get("when")
            result = insert_after(dest, rule, enabled=(not when or when in features))
            if result:
                applied.append(result)
        applied += remove_files(dest, parsed.get("removeFiles", []))
    return applied


def install(name, repo, ref, entry, force, features=frozenset()):
    """Install one skill. Returns (status, metadata_generated, overlay_paths)."""
    dest = ROOT / name
    if dest.exists() and not force:
        return "skipped", False, apply_overlay(name, dest, features)

    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        staged = Path(tmp) / name
        extract(download(repo, ref), entry["path"], staged)
        generated = write_interface(staged, entry.get("interface"))
        overlaid = apply_overlay(name, staged, features)
        if dest.exists():
            shutil.rmtree(dest)
        staged.rename(dest)
    return "installed", generated, overlaid


def iter_local_overlays(manifest_names):
    """Yield self-developed skill names that exist locally and have an overlay dir."""
    if not OVERLAYS.is_dir():
        return
    for path in sorted(p for p in OVERLAYS.iterdir() if p.is_dir()):
        if path.name not in manifest_names and (ROOT / path.name).is_dir():
            yield path.name


def iter_skills(manifest):
    for source in manifest["sources"]:
        for name, entry in source["skills"].items():
            yield name, source["repo"], source["ref"], entry


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--force", action="store_true", help="overwrite skills that already exist")
    parser.add_argument("--only", action="append", metavar="NAME", help="sync only this skill (repeatable)")
    parser.add_argument("--list", action="store_true", help="show the manifest without fetching")
    ov_group = parser.add_mutually_exclusive_group()
    ov_group.add_argument("--openviking", dest="openviking", action="store_true", default=None, help="force-enable OpenViking overlays")
    ov_group.add_argument("--no-openviking", dest="openviking", action="store_false", help="force-disable OpenViking overlays")
    args = parser.parse_args(argv)

    skills = list(iter_skills(json.loads(MANIFEST.read_text(encoding="utf-8"))))
    manifest_names = {name for name, *_ in skills}
    local_overlays = list(iter_local_overlays(manifest_names))

    if args.only:
        only = set(args.only)
        unknown = sorted(only - manifest_names - set(local_overlays))
        if unknown:
            parser.error(f"unknown skill(s): {', '.join(unknown)}")
        skills = [skill for skill in skills if skill[0] in only]
        local_overlays = [name for name in local_overlays if name in only]

    if args.list:
        width = max(len(name) for name, *_ in skills)
        for name, repo, ref, _ in skills:
            state = "present" if (ROOT / name).is_dir() else "missing"
            print(f"{name:<{width}}  {state:<7}  {repo}@{ref[:12]}")
        return 0

    ov_enabled = detect_openviking() if args.openviking is None else args.openviking
    ov_source = "auto" if args.openviking is None else ("--openviking" if ov_enabled else "--no-openviking")
    features = frozenset({"openviking"}) if ov_enabled else frozenset()
    print(f"FEATURES  openviking={'on' if ov_enabled else 'off'} ({ov_source})", flush=True)

    failures = 0
    for name, repo, ref, entry in skills:
        try:
            status, generated, overlaid = install(name, repo, ref, entry, args.force, features)
        except Exception as exc:
            failures += 1
            print(f"{'FAIL':<9} {name}: {exc}", flush=True)
            continue
        suffix = " (+agents/openai.yaml)" if generated else ""
        if overlaid:
            suffix += f" (+overlay: {', '.join(overlaid)})"
        print(f"{status.upper():<9} {name}{suffix}", flush=True)

    for name in local_overlays:
        try:
            overlaid = apply_overlay(name, ROOT / name, features)
        except Exception as exc:
            failures += 1
            print(f"{'FAIL':<9} {name}: {exc}", flush=True)
            continue
        if overlaid:
            print(f"{'LOCAL':<9} {name} (+overlay: {', '.join(overlaid)})", flush=True)

    if failures:
        print(f"\n{failures} skill(s) failed", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:  # e.g. `--list | head`
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(0)
