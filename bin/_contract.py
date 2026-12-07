"""Version 1 thread contracts; stdlib only, templates relative to real repo."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
EXAMPLES = (
    "Describe the objective and the permitted scope of work.",
    "List the authoritative files, links and instructions to read.",
    "Define observable acceptance criteria and commands to verify them.",
    "Describe the deliverable and its recipient.",
)
PLACEHOLDER = re.compile(r"\bTODO\b|\{\{.*?\}\}|<thread-id>|<normalized-id>", re.I)
SECTIONS = ("Job", "Sources", "Judgment", "Output", "Forbidden")


def defaults() -> str:
    return (TEMPLATES / "forbidden-defaults.md").read_text(encoding="utf-8").strip()


def visible_lines(text: str):
    """Ignore comments and fenced examples when recognizing contract sections."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    fence = None
    for line in text.splitlines():
        marker = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if fence:
            if re.fullmatch(r"\s{0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*", line):
                fence = None
            continue
        if marker:
            fence = marker[1]
            continue
        yield line


def validate(text: str) -> list[str]:
    sections: dict[str, list[str]] = {}
    current = None
    errors = []
    for line in visible_lines(text):
        heading = re.match(r"^##\s+(.+?)\s*#*\s*$", line)
        if heading:
            current = heading[1]
            if current in sections and current in SECTIONS:
                errors.append(f"duplicate section: ## {current}")
            sections.setdefault(current, [])
        elif re.match(r"^#\s", line):
            current = None
        elif current:
            sections[current].append(line)
    for name in SECTIONS:
        if name not in sections:
            errors.append(f"missing section: ## {name}")
        elif not any(re.search(r"\w", line) and not line.startswith("#") for line in sections[name]):
            errors.append(f"empty section: ## {name}")
    # Scan raw section content too: placeholders in command examples count.
    section = "title"
    raw_sections: dict[str, list[str]] = {section: []}
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
        raw_sections.setdefault(section, []).append(line)
    for name, lines in raw_sections.items():
        content = " ".join(" ".join(lines).split())
        if PLACEHOLDER.search(content) or any(example in content for example in EXAMPLES):
            errors.append(f"placeholder text in section: {name}")
    forbidden = " ".join(" ".join(sections.get("Forbidden", [])).split())
    for index, rule in enumerate(defaults().splitlines(), 1):
        # Canonical wording, whitespace-insensitive; no marker-only bypass.
        if " ".join(rule.removeprefix("- ").split()) not in forbidden:
            errors.append(f"Forbidden: missing global default {index} (templates/forbidden-defaults.md)")
    return errors


def render(title: str) -> str:
    if not title.strip() or "\n" in title or "\r" in title:
        raise ValueError("title must be a non-empty single line")
    return (TEMPLATES / "thread-contract.md").read_text(encoding="utf-8").replace(
        "{{forbidden_defaults}}", defaults()).replace("{{title}}", title)


def write_new(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        handle.write(text)


def report(results: dict[str, list[str]], as_json: bool) -> int:
    ok = all(not errors for errors in results.values())
    if as_json:
        print(json.dumps({"ok": ok, "files": results}, ensure_ascii=False))
    else:
        for path, errors in results.items():
            print(f"{path}: {'INVALID' if errors else 'OK'}")
            for error in errors:
                print(f"  - {error}")
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="spectrum prompt")
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("new", help="write a skeleton; fill placeholders before check")
    new.add_argument("path", type=Path)
    new.add_argument("--title", default="Thread contract")
    check = sub.add_parser("check", help="validate five sections and global defaults")
    check.add_argument("path")
    check.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "new":
            write_new(args.path, render(args.title))
            print(f"wrote {args.path}")
            return 0
        text = sys.stdin.read() if args.path == "-" else Path(args.path).read_text(encoding="utf-8")
        errors = validate(text)
    except (OSError, ValueError):
        errors = ["cannot read/write UTF-8 file or invalid title (new never overwrites)"]
    return report({str(args.path): errors}, getattr(args, "json", False))
