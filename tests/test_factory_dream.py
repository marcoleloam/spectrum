"""Tests for bin/factory-dream. Run: python3 tests/test_factory_dream.py (or pytest)."""
from __future__ import annotations

import argparse
import datetime
import importlib.machinery
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "bin" / "factory-dream"
PID = "11111111-2222-3333-4444-555555555555"
RAW_SHA = "a" * 64
RAW2_SHA = "b" * 64


def load_module():
    loader = importlib.machinery.SourceFileLoader("factory_dream", str(SCRIPT))
    spec = importlib.util.spec_from_loader("factory_dream", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


fd = load_module()


def link(folder: str, slug: str) -> str:
    return f"projects/{PID}/wiki/{folder}/{PID}--{slug}"


def raw_link(sha: str) -> str:
    return f"projects/{PID}/raw/{sha}.md"


def page(page_id: str, ptype: str = "concept", created: str = "2026-11-01", updated: str = "2026-11-01",
         sources: list[str] | None = None, aliases: list[str] | None = None, body: str = "", reviewed: str = "false",
         extra: str = "") -> str:
    src = sources if sources is not None else [raw_link(RAW_SHA)]
    lines = ["---", f"type: {ptype}", "schema_version: 1", f"project_id: {PID}", f"page_id: {page_id}"]
    lines.append("sources: []" if not src else "sources:")
    lines.extend(f"- '[[{item}]]'" for item in src)
    lines.append("tags: []")
    al = aliases or []
    lines.append("aliases: []" if not al else "aliases:")
    lines.extend(f"- {item}" for item in al)
    lines += [f"reviewed: {reviewed}", f"created: '{created}'", f"updated: '{updated}'"]
    if extra:
        lines.append(extra.rstrip("\n"))
    lines += ["---", body or f"# {page_id}\n\nTexto com fonte [[{raw_link(RAW_SHA)}]].\n"]
    return "\n".join(lines)


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def make_tree(root: Path, pages: dict[str, str], raws: dict[str, str] | None = None) -> Path:
    proj = root / "projects" / PID
    for sha, text in (raws if raws is not None else {RAW_SHA: "Fonte bruta.\n"}).items():
        write(proj, f"raw/{sha}.md", text)
    for rel, text in pages.items():
        write(proj, f"wiki/{rel}", text)
    return proj


def codes(findings: list[dict]) -> list[str]:
    return sorted(item["code"] for item in findings)


def collect(master_pages, branch_pages, raws=None, deletions=None, **kwargs):
    tmp = Path(tempfile.mkdtemp(prefix="fd-test-"))
    master = make_tree(tmp / "master", master_pages, raws)
    branch = make_tree(tmp / "branch", branch_pages, raws)
    findings = fd.collect_findings(branch, master, PID, deletions=deletions, **kwargs)
    return findings


# ---------------------------------------------------------------------------
# dream-check: regression for the review's synthetic page
# ---------------------------------------------------------------------------

def test_regression_synthetic_page_now_fails():
    """The review's synthetic page passed the old gate with zero findings."""
    rel = f"concepts/{PID}--sintetica.md"
    body = (
        "# Sintética\n\n"
        f"Link wiki inexistente [[{link('concepts', 'nao-existe')}]].\n"
        f"Link raw inexistente [[{raw_link('f' * 64)}]].\n"
        "Link solto [[pagina-solta]].\n"
    )
    master = {rel: page("sintetica", created="2026-11-01")}
    branch = {rel: page("sintetica", created="2026-11-05", updated="2026-11-12", sources=[], body=body)}
    findings = collect(master, branch)
    found = codes(findings)
    broken = sorted(item["detail"] for item in findings if item["code"] == "broken_link")
    assert broken == sorted([link("concepts", "nao-existe"), raw_link("f" * 64), "pagina-solta"]), broken
    assert "created_changed" in found, found
    assert "missing_citation_on_change" in found, found


def test_regression_synthetic_new_page_fails():
    rel = f"concepts/{PID}--nova.md"
    body = f"# Nova\n\n[[{link('concepts', 'nao-existe')}]] [[solto]]\n"
    findings = collect({}, {rel: page("nova", sources=[], body=body)})
    found = codes(findings)
    assert found.count("broken_link") == 2, found
    assert "missing_citation_on_change" in found, found


def test_empty_yaml_sources_is_not_a_citation():
    meta = fd.parse_frontmatter(page("x", sources=[]))
    assert meta["sources"] == []
    assert not fd.has_citation(meta, page("x", sources=[], body="# x\n"))
    assert fd.has_citation(meta, page("x", sources=[], body="# x\nver t3-thread://v1/abc-123\n"))


def test_clean_page_has_no_findings():
    rel = f"concepts/{PID}--limpa.md"
    other = f"entities/{PID}--outra.md"
    body = f"# Limpa\n\nVer [[{link('entities', 'outra')}]] e [[{raw_link(RAW_SHA)}]].\n"
    findings = collect({}, {rel: page("limpa", body=body), other: page("outra", ptype="entity")})
    assert findings == [], findings


def test_links_resolve_with_or_without_md():
    rel = f"concepts/{PID}--a.md"
    body = f"# A\n[[{link('concepts', 'b')}.md]] [[{link('concepts', 'b')}|rótulo]] [[{raw_link(RAW_SHA)}]]\n"
    findings = collect({}, {rel: page("a", body=body), f"concepts/{PID}--b.md": page("b")})
    assert "broken_link" not in codes(findings), findings


def test_frontmatter_schema_keys_required_on_changed_pages():
    rel = f"concepts/{PID}--incompleta.md"
    text = f"---\ntype: concept\nproject_id: {PID}\npage_id: incompleta\ncreated: '2026-11-01'\nupdated: '2026-11-01'\n---\n# x\n[[{raw_link(RAW_SHA)}]]\n"
    missing = sorted(i["detail"] for i in collect({}, {rel: text}) if i["code"] == "frontmatter_missing")
    assert missing == sorted(["schema_version", "sources", "tags", "aliases", "reviewed"]), missing


def test_type_folder_and_reviewed_flag():
    rel = f"entities/{PID}--x.md"
    findings = collect({rel: page("x", ptype="entity")}, {rel: page("x", ptype="concept", reviewed="true")})
    found = codes(findings)
    assert "page_folder_type_mismatch" in found and "reviewed_flag_changed" in found, found


def test_reviewed_page_is_protected():
    rel = f"concepts/{PID}--rev.md"
    findings = collect({rel: page("rev", reviewed="true")}, {rel: page("rev", reviewed="true", body="# outro\n[[" + raw_link(RAW_SHA) + "]]\n")})
    assert "reviewed_page_protected" in codes(findings)


def test_missing_primary_source():
    rel = f"concepts/{PID}--circ.md"
    other = f"concepts/{PID}--outra.md"
    findings = collect({}, {rel: page("circ", sources=[link("concepts", "outra")], body="# c\nsem fonte primária\n"),
                            other: page("outra")})
    assert "missing_primary_source" in codes(findings)


# ---------------------------------------------------------------------------
# literal quotes
# ---------------------------------------------------------------------------

RAW_QUOTE = "Mecanismo: Silver usa upsert semdelete_flag;chave ausente permanece.\nA decisão  é   manter\n o histórico separado.\n"


def quote_findings(quote: str, raws=None, extra_pages=None):
    rel = f"concepts/{PID}--q.md"
    body = f"# Q\n\nFonte [[{raw_link(RAW_SHA)}]]: «{quote}».\n"
    pages = {rel: page("q", body=body)}
    pages.update(extra_pages or {})
    return [i for i in collect({}, pages, raws or {RAW_SHA: RAW_QUOTE}) if i["code"].startswith("quote_")]


def test_quote_with_inserted_spaces_fails():
    found = quote_findings("Silver usa upsert sem delete_flag; chave ausente permanece")
    assert codes(found) == ["quote_not_literal"], found


def test_quote_whitespace_normalized_passes():
    assert quote_findings("A decisão é manter o histórico separado.") == []


def test_quote_ellipsis_case_and_insertion_pass():
    assert quote_findings("a decisão é manter … histórico separado") == []
    assert quote_findings("Silver usa upsert semdelete_flag;[…] permanece") == []


def test_quote_not_verified_by_text_the_dream_wrote():
    sibling = f"concepts/{PID}--irma.md"
    rel = f"concepts/{PID}--q.md"
    body = f"# Q\n\nVer [[{link('concepts', 'irma')}]]: «frase inventada pelo sonho».\n"
    pages = {rel: page("q", body=body),
             sibling: page("irma", body=f"# irmã\nfrase inventada pelo sonho [[{raw_link(RAW_SHA)}]]\n")}
    found = [i for i in collect({}, pages) if i["code"].startswith("quote_")]
    assert codes(found) == ["quote_not_literal"], found


def test_quote_from_thread_transcript():
    tmp = Path(tempfile.mkdtemp(prefix="fd-tr-"))
    (tmp / "t.md").write_text("# Thread x\nCite-as: t3-thread://v1/mcp:abc-1\n\n## user 2026\n\nautorizo o deploy\n")
    rel = f"concepts/{PID}--q.md"
    ok = page("q", body="# Q\n«autorizo o deploy» — t3-thread://v1/mcp:abc-1.\n")
    bad = page("q", body="# Q\n«autorizo o deploy em PRD» — t3-thread://v1/mcp:abc-1.\n")
    assert not [i for i in collect({}, {rel: ok}, transcripts_dir=tmp) if i["code"].startswith("quote_")]
    assert codes([i for i in collect({}, {rel: bad}, transcripts_dir=tmp) if i["code"].startswith("quote_")]) == ["quote_not_literal"]


def test_quote_already_on_master_is_not_rechecked():
    rel = f"concepts/{PID}--q.md"
    body = "# Q\n«citação antiga sem fonte»\n"
    findings = collect({rel: page("q", body=body)}, {rel: page("q", updated="2026-11-12", body=body + "\nnovo [[" + raw_link(RAW_SHA) + "]]\n")})
    assert not [i for i in findings if i["code"].startswith("quote_")], findings


# ---------------------------------------------------------------------------
# deletion gates
# ---------------------------------------------------------------------------

RECEIPT = page("cycle-1", ptype="source", aliases=["Publication receipt"],
               body=f"# Publication receipt\n\nWork status: succeeded\n\nRecorded: 2026-11-05T22:04:20+00:00\n\n## Resumo\n\nPublication receipt\n\nStructured evidence and provenance: [[{raw_link(RAW_SHA)}]]\n")
LEDGER = page("ledger", ptype="source", body=f"# Ledger\n\n- PR #1 [[{raw_link(RAW_SHA)}]]\n")
ANSWER = page("answer-1", aliases=["Perguntas — Pendências"], sources=[raw_link(RAW2_SHA)],
              extra=("claims:\n- id: c1\n  category: decision\n  evidence:\n  - path: " + raw_link(RAW2_SHA) +
                     "\n    quote: Manter a estrutura privada\n      fora das entregas.\n"),
              body=f"# Pendências\n\nTexto [[{raw_link(RAW2_SHA)}]]\n")
RAWS2 = {RAW_SHA: "a\n", RAW2_SHA: "Manter a estrutura privada fora das entregas.\n"}
REC_REL = f"sources/{PID}--cycle-1.md"
LEDGER_REL = f"sources/{PID}--ledger.md"
ANS_REL = f"concepts/{PID}--answer-1.md"
STATUS_REL = f"concepts/{PID}--status.md"


def vpath(rel: str) -> str:
    return f"projects/{PID}/wiki/{rel}"


def manifest(*entries, **top):
    return {"deletions": list(entries), "withdrawn": [], **top}


def entry(rel, cls, successors=(), **extra):
    return {"path": vpath(rel), "class": cls, "successors": [vpath(s) for s in successors], "reason": "t", **extra}


# Unchanged pages so one deletion stays under the 25% bulk threshold.
FILLER = {f"entities/{PID}--filler-{n}.md": page(f"filler-{n}", ptype="entity") for n in range(4)}


def deletion_codes(master, branch, deletions, raws=RAWS2):
    master, branch = {**FILLER, **master}, {**FILLER, **branch}
    return codes([i for i in collect(master, branch, raws, deletions=deletions)
                  if i["code"].startswith("deletion_") or i["code"] == "withdrawn_inconsistent"])


def test_deletion_undeclared():
    assert deletion_codes({REC_REL: RECEIPT, LEDGER_REL: LEDGER}, {LEDGER_REL: LEDGER}, None) == ["deletion_undeclared"]


def test_deletion_class_a_receipt_passes():
    found = deletion_codes({REC_REL: RECEIPT, LEDGER_REL: LEDGER}, {LEDGER_REL: LEDGER},
                           manifest(entry(REC_REL, "A", [LEDGER_REL])))
    assert found == [], found


def test_deletion_class_a_not_empty():
    rich = RECEIPT.replace("## Resumo", "Decisão: manter DEV pausado.\n\n## Resumo")
    found = deletion_codes({REC_REL: rich, LEDGER_REL: LEDGER}, {LEDGER_REL: LEDGER},
                           manifest(entry(REC_REL, "A", [LEDGER_REL])))
    assert found == ["deletion_not_empty"], found


def test_deletion_source_orphaned():
    ledger = page("ledger", ptype="source", sources=[raw_link(RAW2_SHA)], body="# Ledger\nsem o raw\n")
    found = deletion_codes({REC_REL: RECEIPT, LEDGER_REL: ledger}, {LEDGER_REL: ledger},
                           manifest(entry(REC_REL, "A", [LEDGER_REL])))
    assert found == ["deletion_source_orphaned"], found


def test_deletion_class_b_alias_quote_and_source():
    weak = page("status", sources=[raw_link(RAW_SHA)], body="# Status\nresumo\n")
    found = deletion_codes({ANS_REL: ANSWER, STATUS_REL: weak}, {STATUS_REL: weak},
                           manifest(entry(ANS_REL, "B", [STATUS_REL])))
    assert found == ["deletion_alias_lost", "deletion_decision_quote_lost", "deletion_source_orphaned"], found
    good = page("status", aliases=["Perguntas — Pendências"], sources=[raw_link(RAW2_SHA)],
                body="# Status\n«Manter a estrutura privada fora das entregas.»\n")
    assert deletion_codes({ANS_REL: ANSWER, STATUS_REL: good}, {STATUS_REL: good},
                          manifest(entry(ANS_REL, "B", [STATUS_REL]))) == []


def test_deletion_class_b_needs_successor_and_dangling_link():
    other = page("outra", body=f"# Outra\nver [[{vpath(ANS_REL).removesuffix('.md')}]] [[{raw_link(RAW2_SHA)}]]\n")
    other_rel = f"concepts/{PID}--outra.md"
    found = deletion_codes({ANS_REL: ANSWER, other_rel: other}, {other_rel: other}, manifest(entry(ANS_REL, "B")))
    assert "deletion_successor_missing" in found and "deletion_dangling_link" in found, found


def test_deletion_page_id_reused_and_protected():
    reused = page("answer-1", aliases=["Perguntas — Pendências"], sources=[raw_link(RAW2_SHA)],
                  body="# x\n«Manter a estrutura privada fora das entregas.»\n")
    new_rel = f"concepts/{PID}--nova.md"
    found = deletion_codes({ANS_REL: ANSWER}, {new_rel: reused}, manifest(entry(ANS_REL, "B", [new_rel])))
    assert "deletion_page_id_reused" in found, found
    reviewed = ANSWER.replace("reviewed: false", "reviewed: true")
    found = deletion_codes({ANS_REL: reviewed, STATUS_REL: reused.replace("answer-1", "status")},
                           {STATUS_REL: reused.replace("answer-1", "status")}, manifest(entry(ANS_REL, "B", [STATUS_REL])))
    assert "deletion_protected" in found, found
    raw_entry = {"path": raw_link(RAW_SHA), "class": "A", "successors": []}
    assert "deletion_protected" in deletion_codes({LEDGER_REL: LEDGER}, {LEDGER_REL: LEDGER}, manifest(raw_entry))


def test_deletion_class_c_and_bulk_need_approval():
    found = deletion_codes({REC_REL: RECEIPT, LEDGER_REL: LEDGER}, {LEDGER_REL: LEDGER}, manifest(entry(REC_REL, "C")))
    assert found == ["deletion_unapproved"], found
    approved = entry(REC_REL, "C", approved_by="Marco", approved_at="2026-11-12")
    assert deletion_codes({REC_REL: RECEIPT, LEDGER_REL: LEDGER}, {LEDGER_REL: LEDGER}, manifest(approved)) == []


def test_deletion_bulk_threshold():
    master = {REC_REL: RECEIPT, LEDGER_REL: LEDGER}
    master.update({f"sources/{PID}--cycle-{n}.md": RECEIPT.replace("cycle-1", f"cycle-{n}") for n in range(2, 4)})
    entries = [entry(f"sources/{PID}--cycle-{n}.md", "A", [LEDGER_REL]) for n in range(1, 4)]
    found = deletion_codes(master, {LEDGER_REL: LEDGER}, manifest(*entries))
    assert found == ["deletion_unapproved"], found
    assert deletion_codes(master, {LEDGER_REL: LEDGER}, manifest(*entries, bulk_approved_by="Marco")) == []


def test_deletion_declared_but_not_removed_and_generated_live():
    found = deletion_codes({REC_REL: RECEIPT, LEDGER_REL: LEDGER}, {REC_REL: RECEIPT, LEDGER_REL: LEDGER},
                           manifest(entry(REC_REL, "A", [LEDGER_REL])))
    assert found == ["deletion_undeclared"], found
    gen = RECEIPT.replace("reviewed: false", "reviewed: false\ncompiler:\n  version: '1'")
    tmp = Path(tempfile.mkdtemp(prefix="fd-gen-"))
    master = make_tree(tmp / "m", {REC_REL: gen, LEDGER_REL: LEDGER, **FILLER}, RAWS2)
    branch = make_tree(tmp / "b", {LEDGER_REL: LEDGER, **FILLER}, RAWS2)
    approved = manifest(entry(REC_REL, "C", approved_by="Marco", approved_at="2026-11-12"))
    live = fd.collect_findings(branch, master, PID, deletions=approved, compiler_is_live=True)
    assert "deletion_generated_page_live" in codes(live)
    off = fd.collect_findings(branch, master, PID, deletions=approved, compiler_is_live=False)
    assert "deletion_generated_page_live" not in codes(off)


# ---------------------------------------------------------------------------
# paths, index, log
# ---------------------------------------------------------------------------

def test_classify_path_schema_exception_is_narrow():
    base = f"projects/{PID}"
    assert fd.classify_path(f"{base}/wiki/schema/config.md", PID) is None
    assert fd.classify_path(f"{base}/wiki/schema/other.md", PID) == "diff_outside_wiki"
    assert fd.classify_path(f"projects/other/wiki/schema/config.md", PID) == "diff_outside_wiki"
    assert fd.classify_path(f"{base}/wiki/log.md", PID) == "log_modified_in_branch"
    assert fd.classify_path(f"{base}/raw/{RAW_SHA}.md", PID) == "raw_modified"
    assert fd.classify_path(f"{base}/wiki/concepts/{PID}--x.md", PID) is None
    assert fd.classify_path("DIFF-SUMMARY.md", PID) == "diff_outside_wiki"


def test_generate_index_format():
    tmp = Path(tempfile.mkdtemp(prefix="fd-idx-"))
    proj = make_tree(tmp, {f"sources/{PID}--b.md": page("b"), f"concepts/{PID}--a.md": page("a"),
                           f"entities/{PID}--c.md": page("c", ptype="entity")})
    write(proj, "wiki/index.md", "old")
    text = fd.generate_index(proj, PID)
    assert text == ("# Índice\n\n"
                    f"- [[{link('concepts', 'a')}]]\n- [[{link('entities', 'c')}]]\n- [[{link('sources', 'b')}]]\n"), text


def test_log_entry_format():
    entry_text = fd.log_entry("2026-11-12", "dream/x/2026-11-12", [("deletions", "A=1 B=0 C=0")])
    out = fd.append_log("# Log\n\n## [2026-11-11] ingest | y\n\nbatch_id: y\n", entry_text)
    assert out.endswith("\n\n## [2026-11-12] dream | dream/x/2026-11-12\n\ndeletions: A=1 B=0 C=0\n"), out


# ---------------------------------------------------------------------------
# transcript export
# ---------------------------------------------------------------------------

def test_plan_parts_lossless_when_it_fits():
    parts, omitted = fd.plan_transcript_parts([100] * 10, 50, cap=700, max_parts=3)
    assert omitted == [] and [i for p in parts for i in p] == list(range(10)), parts
    assert len(parts) == 3


def test_plan_parts_keeps_tail_when_too_big():
    sizes = [100] * 100
    parts, omitted = fd.plan_transcript_parts(sizes, 50, cap=1000, max_parts=2)
    kept = [i for p in parts for i in p]
    assert kept[-1] == 99 and 98 in kept, kept[-5:]
    assert kept[0] == 0, "short head kept"
    assert omitted and min(omitted) > 0 and max(omitted) < 99
    assert len(parts) <= 2


def make_state_db(path: Path, threads: list[dict]) -> None:
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE orchestration_v2_projection_threads (thread_id TEXT, project_id TEXT, title TEXT,
          default_provider TEXT, provider_instance_id TEXT, created_at TEXT, updated_at TEXT,
          deleted_at TEXT, archived_at TEXT, payload_json TEXT);
        CREATE TABLE orchestration_v2_projection_runs (thread_id TEXT, ordinal INTEGER, status TEXT, completed_at TEXT);
        CREATE TABLE orchestration_v2_projection_messages (thread_id TEXT, message_id TEXT, role TEXT,
          created_at TEXT, payload_json TEXT);
    """)
    for t in threads:
        con.execute("INSERT INTO orchestration_v2_projection_threads VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (t["id"], PID, t.get("title", t["id"]), "claude", None, t["ended"], t["ended"], None, None, "{}"))
        if not t.get("no_runs"):
            con.execute("INSERT INTO orchestration_v2_projection_runs VALUES (?,?,?,?)", (t["id"], 1, t.get("status", "completed"), t["ended"]))
        for n, (at, text) in enumerate(t["messages"]):
            con.execute("INSERT INTO orchestration_v2_projection_messages VALUES (?,?,?,?,?)",
                        (t["id"], f"m{n:03d}", "user", at, json.dumps({"text": text})))
    con.commit()
    con.close()


def test_export_oldest_first_cursor_delta_and_backlog():
    tmp = Path(tempfile.mkdtemp(prefix="fd-db-"))
    db = tmp / "state.sqlite"
    make_state_db(db, [
        {"id": "new", "ended": "2026-11-05T00:00:00Z", "messages": [("2026-11-05T00:00:00Z", "novo")]},
        {"id": "old", "ended": "2026-10-01T00:00:00Z", "messages": [("2026-10-01T00:00:00Z", "antigo")]},
        {"id": "mid", "ended": "2026-10-03T00:00:00Z", "messages": [("2026-10-02T00:00:00Z", "lida"), ("2026-10-03T00:00:00Z", "delta")]},
        {"id": "done", "ended": "2026-10-02T00:00:00Z", "messages": [("2026-10-02T00:00:00Z", "toda lida")]},
        {"id": "running", "ended": "2026-10-02T00:00:00Z", "status": "running", "messages": [("2026-10-02T00:00:00Z", "x")]},
    ])
    old_state = fd.T3_STATE
    fd.T3_STATE = db
    try:
        cursors = {"mid": {"last_message_at": "2026-10-02T00:00:00Z", "last_message_id": "m000"},
                   "done": {"last_message_at": "2026-10-02T00:00:00Z", "last_message_id": "m000"}}
        threads, info = fd.list_finished_threads(PID, None, cursors)
        assert [t["thread_id"] for t in threads] == ["old", "mid", "new"], threads
        reasons = {s["thread_id"]: s["reason"] for s in info["skipped"]}
        assert reasons == {"done": "no_new_messages", "running": "in_flight:running"}, reasons
        exported, backlog, empty = fd.export_transcripts(PID, tmp / "out", threads, cap=2)
        assert [e["thread_id"] for e in exported] == ["old", "mid"]
        assert [b["thread_id"] for b in backlog] == ["new"]
        mid = exported[1]
        assert mid["messages_new"] == 1 and mid["cursor_to"]["last_message_id"] == "m001"
        text = (tmp / "out" / mid["file"]).read_text()
        assert "delta" in text and "lida\n" not in text, text
    finally:
        fd.T3_STATE = old_state


def test_legacy_watermark_becomes_cursor():
    cursors = fd.thread_cursors({"thread_ids": ["a"], "merged_at": "2026-11-01T00:00:00Z",
                                 "threads": {"b": {"last_message_at": "x", "last_message_id": "y"}}})
    assert cursors["a"]["last_message_at"] == "2026-11-01T00:00:00Z" and cursors["b"]["last_message_id"] == "y"


# ---------------------------------------------------------------------------
# merge (temporary vault) and retention
# ---------------------------------------------------------------------------

GIT_ENV = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
           "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def sh(*cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, check=True, text=True, capture_output=True).stdout.strip()


def setup_vault(tmp: Path, declare: bool = True) -> tuple[Path, Path, str]:
    vault = tmp / "vault"
    vault.mkdir()
    sh("git", "init", "-q", "-b", "master", cwd=vault)
    proj = make_tree(vault, {REC_REL: RECEIPT, LEDGER_REL: LEDGER, **FILLER}, RAWS2)
    write(proj, "wiki/index.md", fd.generate_index(proj, PID))
    write(proj, "wiki/log.md", "# Log\n\n## [2026-11-01] ingest | x\n\nbatch_id: x\n")
    sh("git", "add", "projects", cwd=vault)
    sh("git", "commit", "-q", "-m", "base", cwd=vault)
    branch = f"dream/{PID}/2026-11-12"
    home = tmp / "factory" / "dreams" / PID / "2026-11-12"
    home.mkdir(parents=True)
    worktree = home / "wiki"
    sh("git", "-C", str(vault), "worktree", "add", "-q", "-b", branch, str(worktree), "master")
    wproj = worktree / "projects" / PID
    (wproj / "wiki" / REC_REL).unlink()
    write(wproj, f"wiki/concepts/{PID}--nova.md", page("nova", created="2026-11-12", updated="2026-11-12"))
    sh("git", "add", "-A", "projects", cwd=worktree)
    sh("git", "commit", "-q", "-m", "dream", cwd=worktree)
    inputs = home / "inputs"
    inputs.mkdir()
    if declare:
        (inputs / "deletions.json").write_text(json.dumps(manifest(entry(REC_REL, "A", [LEDGER_REL]))))
    (inputs / "transcript-export.json").write_text(json.dumps({"threads": [
        {"thread_id": "t1", "cursor_to": {"last_message_at": "2026-11-11T10:00:00Z", "last_message_id": "m9"}}]}))
    return vault, home, branch


class Env:
    def __init__(self, tmp: Path, vault: Path):
        self.values = {**GIT_ENV, "FACTORY_VAULT": str(vault)}
        self.saved = {}
        self.tmp = tmp

    def __enter__(self):
        for key, value in self.values.items():
            self.saved[key] = os.environ.get(key)
            os.environ[key] = value
        self.root, self.state = fd.SPECTRUM_HOME, fd.T3_STATE
        fd.SPECTRUM_HOME = self.tmp / "factory"
        fd.T3_STATE = self.tmp / "missing.sqlite"
        return self

    def __exit__(self, *exc):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        fd.SPECTRUM_HOME, fd.T3_STATE = self.root, self.state


def test_merge_requires_yes():
    try:
        fd.merge_cmd(argparse.Namespace(project=PID, branch="dream/x/2026-11-12", yes=False))
    except SystemExit as exc:
        assert exc.code == 1
    else:
        raise AssertionError("merge without --yes must refuse")


def test_merge_in_temp_vault():
    tmp = Path(tempfile.mkdtemp(prefix="fd-merge-"))
    vault, home, branch = setup_vault(tmp)
    with Env(tmp, vault):
        before = sh("git", "rev-parse", "master", cwd=vault)
        assert not (tmp / "factory" / "dreams" / PID / "last-dream.json").exists()
        rc = fd.merge_cmd(argparse.Namespace(project=PID, branch=branch, yes=True))
        assert rc == 0
        after = sh("git", "rev-parse", "master", cwd=vault)
        assert after != before
        parents = sh("git", "rev-list", "--parents", "-n", "1", "master", cwd=vault).split()
        assert len(parents) == 3, "merge commit with two parents"
        proj = vault / "projects" / PID
        index = (proj / "wiki" / "index.md").read_text()
        assert "--nova" in index and "--cycle-1" not in index, index
        log = (proj / "wiki" / "log.md").read_text()
        assert f"] dream | {branch}\n" in log and "deletions: A=1 B=0 C=0" in log, log
        assert sh("git", "status", "--porcelain", cwd=vault) == ""
        mark = json.loads((tmp / "factory" / "dreams" / PID / "last-dream.json").read_text())
        assert mark["master_commit"] == after and mark["threads"]["t1"]["last_message_id"] == "m9"
        assert json.loads((home / "inputs" / "decision.json").read_text())["decision"] == "merged"


def test_merge_refuses_failed_check_and_keeps_watermark():
    tmp = Path(tempfile.mkdtemp(prefix="fd-merge-bad-"))
    vault, home, branch = setup_vault(tmp, declare=False)
    with Env(tmp, vault):
        before = sh("git", "rev-parse", "master", cwd=vault)
        try:
            fd.merge_cmd(argparse.Namespace(project=PID, branch=branch, yes=True))
        except SystemExit:
            pass
        else:
            raise AssertionError("undeclared deletion must block the merge")
        assert sh("git", "rev-parse", "master", cwd=vault) == before
        assert not (tmp / "factory" / "dreams" / PID / "last-dream.json").exists()
        assert not (home / "inputs" / "decision.json").exists()


def test_check_runs_on_committed_branch_without_worktrees():
    tmp = Path(tempfile.mkdtemp(prefix="fd-check-"))
    vault, home, branch = setup_vault(tmp)
    with Env(tmp, vault):
        listed = sh("git", "worktree", "list", cwd=vault)
        report = fd.run_check({"id": PID, "t3_project_id": PID}, branch, use_worktree=False)
        assert report["ok"], report["findings"]
        assert report["deletion_counts"] == {"A": 1, "B": 0, "C": 0}
        assert sh("git", "worktree", "list", cwd=vault) == listed, "check must not add worktrees"


OLD_EXPORT_COMPLETE = (
    "# Thread old-1\nCite-as: t3-thread://v1/old-1\n\n"
    "## user 2026-10-20T10:00:00.000Z\n\nprimeira\n\n"
    "## assistant 2026-10-20T10:05:00.000Z\n\nresposta com linha\n## não é cabeçalho de mensagem\n\n"
)
OLD_EXPORT_TRUNCATED = (
    "# Thread old-2\nCite-as: t3-thread://v1/old-2\n\n"
    "## user 2026-10-27T13:00:00.000Z\n\ninício\n\n"
    "## assistant 2026-10-30T23:32:00.000Z\n\núltima mensagem escrita\n\n"
    "\n_Transcript truncated to the size cap. Earlier messages were kept._\n"
)


def write_old_format_export(inputs: Path) -> None:
    """transcript-export.json as written by the pre-cursor script (pilot 2026-11-12)."""
    transcripts = inputs / "transcripts"
    transcripts.mkdir(parents=True, exist_ok=True)
    (transcripts / "ended--1--old-1.md").write_text(OLD_EXPORT_COMPLETE)
    (transcripts / "ended--2--old-2.md").write_text(OLD_EXPORT_TRUNCATED)
    (inputs / "transcript-export.json").write_text(json.dumps({
        "status": "exported", "cap": 100, "since": None, "already_consumed": [],
        "skipped": [{"thread_id": "busy", "reason": "in_flight:interrupted"}],
        "threads": [
            {"thread_id": "old-1", "file": "ended--1--old-1.md", "ended_at": "2026-10-20T10:06:00Z",
             "messages_written": 2, "messages_total": 2, "truncated": False},
            {"thread_id": "old-2", "file": "ended--2--old-2.md", "ended_at": "2026-11-02T23:30:00Z",
             "messages_written": 2, "messages_total": 5, "truncated": True},
        ]}))


def test_merge_old_format_export_derives_cursors():
    tmp = Path(tempfile.mkdtemp(prefix="fd-merge-old-"))
    vault, home, branch = setup_vault(tmp)
    write_old_format_export(home / "inputs")
    with Env(tmp, vault):
        assert fd.merge_cmd(argparse.Namespace(project=PID, branch=branch, yes=True)) == 0
    mark = json.loads((tmp / "factory" / "dreams" / PID / "last-dream.json").read_text())
    assert mark["consumed_threads"] == ["old-1", "old-2"], mark["consumed_threads"]
    full, cut = mark["threads"]["old-1"], mark["threads"]["old-2"]
    assert full["last_message_at"] == "2026-10-20T10:05:00.000Z" and full["last_message_id"] == ""
    assert full["approximate"] == "timestamp_only" and full["complete"] is True and not full.get("inclusive")
    # Truncated: cursor at the last message written, not at ended_at.
    assert cut["last_message_at"] == "2026-10-30T23:32:00.000Z" and cut["complete"] is False and cut["inclusive"] is True
    assert mark["cursor_quality"] == {"exact": 0, "approximate": 2, "partial": 1}
    assert {b["thread_id"] for b in mark["backlog"]["threads"]} >= {"old-2"}
    assert mark["backlog_count"] == len(mark["backlog"]["threads"])


def test_approximate_cursor_semantics():
    complete = {"last_message_at": "2026-10-20T10:05:00.000Z", "last_message_id": "", "approximate": "timestamp_only"}
    cut = {**complete, "inclusive": True}
    assert not fd._after_cursor("2026-10-20T10:05:00.000Z", "m9", complete)
    assert fd._after_cursor("2026-10-20T10:05:00.001Z", "m0", complete)
    assert fd._after_cursor("2026-10-20T10:05:00.000Z", "m9", cut), "boundary re-read when the export was cut"
    assert not fd._after_cursor("2026-10-20T10:04:59.999Z", "m9", cut)


def test_backlog_from_state_counts_never_read_partial_and_interrupted():
    tmp = Path(tempfile.mkdtemp(prefix="fd-backlog-"))
    db = tmp / "state.sqlite"
    make_state_db(db, [
        {"id": "read", "ended": "2026-10-20T10:06:00Z", "messages": [("2026-10-20T10:05:00.000Z", "x")]},
        {"id": "cut", "ended": "2026-11-02T00:00:00Z", "messages": [("2026-10-30T23:32:00.000Z", "a"), ("2026-11-01T00:00:00.000Z", "b")]},
        {"id": "old", "ended": "2026-10-01T00:00:00Z", "messages": [("2026-10-01T00:00:00.000Z", "x")]},
        {"id": "stop", "ended": "2026-10-02T00:00:00Z", "status": "interrupted", "messages": [("2026-10-02T00:00:00.000Z", "x")]},
        {"id": "live", "ended": "2026-10-02T00:00:00Z", "status": "running", "messages": [("2026-10-02T00:00:00.000Z", "x")]},
        {"id": "norun", "ended": "2026-10-02T00:00:00Z", "no_runs": True, "messages": [("2026-10-02T00:00:00.000Z", "x")]},
    ])
    cursors = {
        "read": {"last_message_at": "2026-10-20T10:05:00.000Z", "last_message_id": "", "approximate": "timestamp_only", "complete": True},
        "cut": {"last_message_at": "2026-10-30T23:32:00.000Z", "last_message_id": "", "approximate": "timestamp_only", "complete": False, "inclusive": True},
    }
    saved = fd.T3_STATE
    fd.T3_STATE = db
    try:
        backlog = fd.compute_backlog(PID, cursors)
    finally:
        fd.T3_STATE = saved
    states = {b["thread_id"]: b["state"] for b in backlog["threads"]}
    assert states == {"cut": "partial", "old": "never_read", "stop": "never_read", "live": "in_flight",
                      "norun": "no_runs"}, states
    assert backlog["count"] == 5


def test_gc_retention():
    tmp = Path(tempfile.mkdtemp(prefix="fd-gc-"))
    root = tmp / "factory"
    now = datetime.datetime.now(datetime.timezone.utc)
    cases = {"old": now - datetime.timedelta(days=10), "recent": now - datetime.timedelta(days=2), "open": None}
    for name, decided in cases.items():
        transcripts = root / "dreams" / PID / name / "inputs" / "transcripts"
        transcripts.mkdir(parents=True)
        (transcripts / "t.md").write_text("x")
        if decided:
            (transcripts.parent / "decision.json").write_text(json.dumps({"decision": "merged", "at": decided.isoformat()}))
    (tmp / "vault" / "projects" / PID).mkdir(parents=True)
    with Env(tmp, tmp / "vault"):
        fd.gc_cmd(argparse.Namespace(project=PID, days=7, yes=False))
        assert (root / "dreams" / PID / "old" / "inputs" / "transcripts").exists(), "dry run keeps files"
        fd.gc_cmd(argparse.Namespace(project=PID, days=7, yes=True))
    assert not (root / "dreams" / PID / "old" / "inputs" / "transcripts").exists()
    assert (root / "dreams" / PID / "recent" / "inputs" / "transcripts").exists()
    assert (root / "dreams" / PID / "open" / "inputs" / "transcripts").exists()


def main() -> int:
    tests = [(name, obj) for name, obj in sorted(globals().items()) if name.startswith("test_") and callable(obj)]
    failed = 0
    for name, test in tests:
        try:
            test()
        except Exception:  # noqa: BLE001
            failed += 1
            print(f"FAIL {name}")
            traceback.print_exc()
        else:
            print(f"ok   {name}")
    print(f"\n{len(tests) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
