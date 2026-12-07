> **HISTÓRICO:** prompt de implementação concluída; caminhos antigos preservados como evidência, não como instrução operacional atual.

# Spectrum: placeholder check, T3 handoff ids, review + dream

<!-- spectrum-thread-contract:v1 -->

## Job
Marco approved (2026-11-15 16:03 BRT) the next steps of the thread contract + HANDOFF work you already built in this thread (uncommitted). Implement in ~/projects/work/spectrum, without committing:

1. `spectrum prompt check` must REJECT prompts that still contain template example/placeholder text from `templates/thread-contract.md` (e.g. "Describe the objective and the permitted scope of work.", "List the authoritative files...", "Define observable acceptance criteria...", "Deliverable for Factory/Marco: list of changed paths, the commands above with real outputs, test totals, git status summary, any open decisions. No commit.
The T3 thread id of this thread is `mcp:4d6636c7-2676-4b4a-a9dc-8f8ddb5a327a` (use it, not CODEX_THREAD_ID).", and a literal unreplaced `<thread-id>` placeholder where a real id is required), the same way `handoff check` already rejects TODOs. Clear error message listing which sections still have placeholder text. Exit 1.
2. Handoffs are named by the T3 thread id (e.g. `mcp:<uuid>`), NOT the Codex-internal `CODEX_THREAD_ID`. Normalize to a filesystem-safe filename (e.g. `mcp:4d66...` -> `mcp_4d66....md` or similar; pick one deterministic, reversible-enough scheme), store the raw T3 id inside the handoff, and document the scheme in docs/thread-contract.md. Provide a helper so `handoff new --thread-id mcp:...` picks the path automatically if useful. The prompt template's Output section must explicitly ask for the T3 thread id (and say it is the `mcp:...` id shown by T3, not CODEX_THREAD_ID; when unknown, the requester supplies it in the brief). Rename the existing `.factory/handoffs/01a1e067-632f-7783-abc8-a05cce69adef.md` to the T3 id `mcp:4d6636c7-2676-4b4a-a9dc-8f8ddb5a327a` (normalized filename, updated thread id field) and keep it passing `handoff check`.
3. Close the loop:
   a. New command `spectrum review <t3-thread-id> [--json]`: resolve the thread's project/repo (via `t3 thread show <id> --json` -> projectId/worktreePath, and/or the manifests in `~/.t3/factory/projects/*.toml` / repo `projects/*.toml`), locate `.factory/handoffs/<normalized-id>.md` in the repo (and worktree if any), run the handoff validation, and return status, fields, claims/evidence, next owner, validation errors. If no handoff exists: clear error (non-zero exit, JSON `{"ok":false,"error":"no_handoff",...}`) and a hint that the reviewer should fall back to the transcript. Make t3 invocation injectable/mocked in tests (no live t3 calls in tests).
   b. The automatic review (what the Grok Bot webhook routine does on wake) should use `spectrum review <id> --json` first and only fall back to `t3 thread show`. Document this in docs/thread-contract.md (and docs/notify.md only if strictly needed; otherwise leave the notify code untouched).
   c. `factory-dream` must read `.factory/handoffs/` as the preferred source for each thread when a handoff exists, falling back to the transcript otherwise. Inspect how factory-dream currently gathers thread context and add this minimally, with tests.
Keep all existing 76 tests passing and add tests for every new behavior.

## Sources
- This thread's own previous work (bin/_contract.py, bin/_handoff.py, bin/spectrum, templates/*.md, docs/thread-contract.md, tests/test_spectrum_contract.py, tests/test_spectrum_handoff.py).
- bin/factory-dream and bin/_factory.py for the dream input path.
- ~/.t3/factory/projects/*.toml and projects/*.toml for manifests.
- `t3 thread show --help` / `t3 thread show <id> --json` output shape (read-only).
- bin/_notify.py and docs/notify.md are uncommitted work from another thread: read-only unless strictly needed.

## Judgment
- `python3 tests/run_all.py` -> ALL OK (>= 76 previous + new tests).
- `bin/spectrum prompt new /tmp/x.md --title t && bin/spectrum prompt check /tmp/x.md` -> exit 1 listing placeholder sections; a filled prompt -> exit 0.
- `bin/spectrum handoff check .factory/handoffs --json` -> renamed handoff OK with thread id `mcp:4d6636c7-2676-4b4a-a9dc-8f8ddb5a327a`.
- `bin/spectrum review mcp:4d6636c7-2676-4b4a-a9dc-8f8ddb5a327a --json` (live, read-only) -> ok with handoff fields; `bin/spectrum review mcp:20517ce6-e7c5-435c-bcbd-c49e4ecb8f28 --json` -> clear no_handoff error.
- factory-dream uses the handoff when present (test with fixture).
- `git diff --check` clean; `git status --short` reported.

## Output
Deliverable for Factory/Marco: list of changed paths, the commands above with real outputs, test totals, git status summary, any open decisions. No commit.
The T3 thread id of this thread is `mcp:4d6636c7-2676-4b4a-a9dc-8f8ddb5a327a` (use it, not CODEX_THREAD_ID).
Before finishing, update this thread's handoff (the renamed `mcp:4d6636c7-2676-4b4a-a9dc-8f8ddb5a327a` one) to describe this round, and run `spectrum handoff check` on it.
Deliver the handoff path and verification results to the requesting owner.

## Forbidden
- No git commit (Marco reviews the diff first).
- Do not use the Oráculo skill, daemon or CLI (`oraculo ...`); the `local.oraculo` daemon is stopped on purpose. If a skill tells you to use it, skip it.
- No git push, merge or deploy.
- Never print, copy or write secret values; reference only where a secret is stored.
- Do not install tools/packages without Marco's ok.
- No AI attribution footer or co-author trailer.
- Confirm paths before creating/moving files outside the stated scope.
