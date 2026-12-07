# Dream instructions — example-project

High-level steering for the Factory dream of a project's second-brain wiki. The dream reads the current wiki, finished T3 transcripts since the last dream, and new raw snapshots, then writes a reorganized wiki to a staging branch. These instructions apply to the whole synthesis. They are not line edits: do not write “change sentence X to Y” here; it will be ignored.

Language: pt-BR for synthesis. Keep technical names, IDs, and literal quotations unchanged.

## Focus

- Durable delivery decisions for the project: architecture layers, pipelines, load strategies, environment separation (DEV vs PRD).
- Standing constraints, accepted architecture choices, task status that is still true, and lessons a new T3 thread would otherwise rediscover.
- Operator decisions that changed a previous rule (keep the latest as the current value).
- Ignore one-off debugging, transient stack traces, disk-space firefighting detail, and tool chatter unless they produced a lasting rule.

## Preserve verbatim

- Pages with `reviewed: true` (do not edit; if something is stale, add a suggestion in `dream-suggestions.md` on the dream branch).
- Client legal names and identifiers already published in this wiki (project IDs, cloud project ids already recorded, pipeline names, table names).
- Quoted operator decisions, especially the standing rule that internal agent/auth infrastructure stays out of client deliverables (that rule itself belongs in this private wiki).
- Existing `page_id` and `created` on pages you update.

## Contradictions

When a newer source contradicts an older value, keep the latest as the current value, cite both the new source (raw hash and/or `t3-thread://v1/<threadId>`) and the superseded page, and record the date. Also keep a short Contradictions section with the older value and its source, so history is not erased.

## Output conventions

- Pages only under `wiki/entities`, `wiki/concepts`, and `wiki/sources`.
- Filename: `<project_key>--<slug>.md`, where project_key is the T3 project id `<t3-project-id>`.
- Required frontmatter: `page_id`, `project_id`, `type`, `schema_version`, `created`, `updated`, `aliases`, `tags`, `reviewed`, plus citations (`sources` as a YAML list of full vault-relative wiki-links, and/or `source_note`).
- Wiki-links must be full vault-relative paths, e.g. `[[projects/<t3-project-id>/wiki/concepts/<t3-project-id>--slug]]`.
- Do not copy full transcripts into the wiki. Do not write `raw/`, `index.md`, `log.md`, or `wiki/schema/` (the check/publisher regenerate index and log).
- Never store tokens, keys, passwords, PATs, or connection strings. Record only where a secret lives, never the value.
- Prefer merging near-duplicate source pages and collapsing one-off `answer-*` / hash-named concept pages into durable named concepts when the content is the same decision.

## Auto-merge (optional, default off)

```toml
auto_merge = false
auto_merge_max_pages = 25
```
