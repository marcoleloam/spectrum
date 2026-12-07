# {{title}}

<!-- spectrum-thread-contract:v1 -->

## Job
Describe the objective and the permitted scope of work.

## Sources
List the authoritative files, links and instructions to read.

## Judgment
Define observable acceptance criteria and commands to verify them.

## Output
Describe the deliverable and its recipient.
Use the raw T3 thread id (`mcp:...`) shown by T3, never CODEX_THREAD_ID.
When unknown, the requester must supply the T3 id in the brief.
Before finishing, write `.factory/handoffs/<normalized-id>.md` using
`spectrum handoff new --thread-id <thread-id>`.
Fill in the handoff and run `spectrum handoff check .factory/handoffs/<normalized-id>.md`.
Deliver the handoff path and verification results to the requesting owner.

## Forbidden
{{forbidden_defaults}}
