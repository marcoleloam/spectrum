"""TOML front matter and tagged Markdown claims for per-thread handoffs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import tomllib
from urllib.parse import quote

from _contract import TEMPLATES, report, write_new

REQUIRED = ("task", "status", "output", "sources", "next_owner")
TAG = re.compile(r"^\[(VERIFIED|INFERRED|UNKNOWN)\]\s+\S")
PLACEHOLDER = re.compile(r"\bTODO\b|\{\{.*?\}\}|<thread-id>", re.I)


def valid_thread_id(value: object) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", value))


def filename(thread_id: str) -> str:
    """Percent-encode the raw T3 id; reversible with urllib.parse.unquote."""
    if not valid_thread_id(thread_id):
        raise ValueError("invalid T3 thread id")
    return quote(thread_id, safe="") + ".md"


def read_document(text: str) -> tuple[dict, list[str]]:
    lines = text.splitlines()
    end = lines.index("+++", 1)
    fields = tomllib.loads("\n".join(lines[1:end]))
    claims = [line.removeprefix("- ") for line in lines[end + 1:]
              if line.strip() and not re.match(r"^#{1,6} \S", line)]
    return fields, claims


def locate(thread_id: str, roots: list[Path]) -> dict:
    """Worktree first. Invalid existing files are reported, not silently skipped."""
    checked = []
    for root in dict.fromkeys(roots):
        path = root / ".factory/handoffs" / filename(thread_id)
        checked.append(str(path))
        if not path.exists():
            continue
        try:
            text = path.read_text(encoding="utf-8")
            errors = validate(text)
            fields, claims = read_document(text) if not errors else ({}, [])
            if not errors and fields.get("thread_id") != thread_id:
                errors.append("thread_id does not match requested T3 id")
            return {"ok": not errors, "path": str(path), "fields": fields,
                    "claims": claims, "errors": errors, "text": text}
        except (OSError, UnicodeError):
            return {"ok": False, "path": str(path), "errors": ["cannot read UTF-8 handoff"]}
    return {"ok": False, "error": "no_handoff", "searched": checked, "errors": []}


def claim_errors(value: object, label: str) -> list[str]:
    if not isinstance(value, str) or not value.strip():
        return [f"{label}: expected non-empty tagged string"]
    errors = []
    for line in value.splitlines():
        if line.strip() and not TAG.match(line.strip()):
            errors.append(f"{label}: claim requires [VERIFIED], [INFERRED] or [UNKNOWN]")
    if PLACEHOLDER.search(value):
        errors.append(f"{label}: unresolved placeholder")
    return errors


def validate(text: str) -> list[str]:
    lines = text.splitlines()
    if not lines or lines[0] != "+++" or "+++" not in lines[1:]:
        return ["missing TOML front matter delimited by +++"]
    end = lines.index("+++", 1)
    try:
        data = tomllib.loads("\n".join(lines[1:end]))
    except tomllib.TOMLDecodeError:
        return ["invalid TOML front matter"]  # Never echo potentially sensitive values.
    errors = []
    for field in REQUIRED:
        if field not in data:
            errors.append(f"missing field: {field}")
    for field, value in data.items():
        if field == "status":
            if value not in ("complete", "partial", "blocked"):
                errors.append("status: expected complete|partial|blocked")
        elif field == "thread_id":
            if not valid_thread_id(value):
                errors.append("thread_id: expected a non-empty safe identifier")
        elif field == "sources":
            if not isinstance(value, list) or not value:
                errors.append("sources: expected non-empty array of tagged strings")
            else:
                for index, source in enumerate(value):
                    errors.extend(claim_errors(source, f"sources[{index}]"))
        elif field in ("task", "output", "next_owner", "decisions", "uncertainties", "do_not_assume"):
            errors.extend(claim_errors(value, field))
        else:
            errors.append("unknown front matter field")
    claims = 0
    for number, line in enumerate(lines[end + 1:], end + 2):
        if not line.strip() or re.match(r"^#{1,6} \S", line):
            continue
        claims += 1
        errors.extend(claim_errors(line.removeprefix("- "), f"line {number}"))
    if not claims:
        errors.append("body: at least one tagged claim is required")
    return errors


def render(thread_id: str | None) -> str:
    text = (TEMPLATES / "HANDOFF.md").read_text(encoding="utf-8")
    if thread_id is not None:
        if not valid_thread_id(thread_id):
            raise ValueError("invalid thread identifier")
        text = text.replace("+++\n", "+++\nthread_id = " + json.dumps(thread_id) + "\n", 1)
    return text


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="spectrum handoff")
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("new", help="write a skeleton; TODO placeholders fail check")
    new.add_argument("path", type=Path, nargs="?")
    new.add_argument("--thread-id")
    check = sub.add_parser("check", help="validate a file or recursively validate *.md in a directory")
    check.add_argument("path", type=Path)
    check.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    results = {}
    try:
        if args.command == "new":
            if args.path is None:
                if not args.thread_id:
                    parser.error("new requires path or --thread-id")
                args.path = Path(".factory/handoffs") / filename(args.thread_id)
            write_new(args.path, render(args.thread_id))
            print(f"wrote {args.path}; fill TODO placeholders before check")
            return 0
        paths = sorted(args.path.rglob("*.md")) if args.path.is_dir() else [args.path]
        if not paths:
            results[str(args.path)] = ["no Markdown handoffs found"]
        for path in paths:
            try:
                results[str(path)] = validate(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError):
                results[str(path)] = ["cannot read UTF-8 handoff file"]
    except (OSError, ValueError):
        results[str(args.path)] = ["cannot read/write file or invalid thread identifier (new never overwrites)"]
    return report(results, getattr(args, "json", False))
