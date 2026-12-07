"""Resolve T3 metadata and review the validated per-thread handoff."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tomllib

import _handoff as H


def t3_show(thread_id: str) -> dict:
    result = subprocess.run(["t3", "thread", "show", thread_id, "--json", "--messages", "0"],
                            capture_output=True, text=True, timeout=30, check=True)
    return json.loads(result.stdout)["thread"]


def project_roots(project_id: str, manifest_dirs=None, database=None) -> list[Path]:
    home = Path(os.environ.get("SPECTRUM_HOME") or os.environ.get("FACTORY_ROOT") or "~/.t3/spectrum").expanduser()
    folders = manifest_dirs if manifest_dirs is not None else [home / "projects", Path(__file__).resolve().parent.parent / "projects"]
    roots = []
    for folder in folders:
        for path in sorted(folder.glob("*.toml")):
            with path.open("rb") as handle:
                data = tomllib.load(handle)
            if data.get("t3_project_id") == project_id and data.get("repo_path"):
                roots.append(Path(os.path.expandvars(data["repo_path"])).expanduser().resolve())
    if not roots:
        db = database if database is not None else Path(os.environ.get("FACTORY_T3_STATE", "~/.t3/userdata/statev2.sqlite")).expanduser()
        if db.is_file():
            with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as conn:
                row = conn.execute("SELECT workspace_root FROM projection_projects WHERE project_id=? AND deleted_at IS NULL", (project_id,)).fetchone()
                if row and row[0]:
                    roots.append(Path(row[0]).expanduser().resolve())
    return list(dict.fromkeys(roots))


def review(thread_id: str, *, show=t3_show, resolve=project_roots) -> dict:
    if not H.valid_thread_id(thread_id):
        return {"ok": False, "error": "invalid_thread_id"}
    try:
        thread = show(thread_id)
        if thread.get("threadId") != thread_id:
            raise ValueError("thread identity mismatch")
        roots = resolve(thread["projectId"])
        if thread.get("worktreePath"):
            roots.insert(0, Path(thread["worktreePath"]).expanduser().resolve())
        if not roots:
            return {"ok": False, "error": "repo_not_found", "thread_id": thread_id}
        result = H.locate(thread_id, roots)
        result.pop("text", None)
        result.update(thread_id=thread_id, project_id=thread["projectId"], thread_link=thread.get("link"))
        if result["ok"]:
            result.update(status=result["fields"]["status"], next_owner=result["fields"]["next_owner"], evidence=result["fields"]["sources"])
        else:
            result.setdefault("error", "invalid_handoff")
            result["hint"] = "Fall back to the transcript with t3 thread show; do not assume completion."
        return result
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, subprocess.SubprocessError):
        return {"ok": False, "error": "thread_resolution_failed", "thread_id": thread_id,
                "hint": "Check T3 availability, manifests and project metadata."}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="spectrum review")
    parser.add_argument("thread_id")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = review(args.thread_id)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1
