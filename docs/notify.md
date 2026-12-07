# Spectrum notifications

`spectrum notify watch` polls the local T3 `statev2.sqlite` projections every
60 seconds using SQLite read-only mode. It selects thread/project metadata,
the latest run status and run ID, and pending runtime request IDs and count. It never reads
message content. The first successful snapshot establishes a baseline; subsequent
snapshots enqueue new run ends (`completed`, `failed`, `error`) and pending requests,
even when the thread stays in the same state.
New threads discovered after the baseline are eligible immediately.

Archived/deleted projects and threads, settled threads, titles containing the
whole words `notify`, `watcher` or `watchdog`, and explicitly excluded thread IDs
are ignored. Installation captures the calling T3/Codex thread IDs into the
LaunchAgent environment. Additional IDs can be supplied through the comma-separated
`SPECTRUM_NOTIFY_IGNORE_THREADS` environment variable.

Both Grok Bot and OpenBot are enabled by default and deliver independently,
concurrently, with separate pending/sent/backoff state. Optional runtime config
`~/.t3/spectrum/config/notify.json` lists enabled targets:

```json
{"enabled_targets": ["grokbot", "openbot"]}
```

An empty list disables delivery. Unknown targets or malformed config fail closed.
Credentials come only from generic Keychain items, each containing `<url> <secret>`:

- Grok Bot: service `Spectrum.Webhook.grokbot`, account `factory`.
- OpenBot: service `Spectrum.Webhook.openbot`, account `spectrum`.

HTTPS without URL userinfo is required; redirects are refused. Missing/invalid
credentials skip only that target, retaining its queued events while the watcher
continues. Response bodies and exception messages are never logged.

OpenBot retains `notify-state.json`; Grok Bot uses `notify-grokbot-state.json`.
`notify-targets.json` tracks enabled targets. A newly enabled target baselines
current identities on its first snapshot, without replaying acknowledged historical
events. Re-enabling a target baselines current identities and drops its old queue;
only subsequent observations send. Keep all three files across restarts.

State and sanitized rotating logs live in `~/.t3/spectrum/run/`. Event identities are persisted atomically across restarts. Each pending request
uses `(thread_id, "pending", "request", runtime_request_id)`; each ended run uses
`(thread_id, state, "run", run_id)`. Multiple pending requests produce separate
events: adding or removing another request never resends an existing one. A later
run ending in the same state produces a new event. Baseline identities remain
suppressed even if they disappear and reappear.

Version 1 state migrates on the first successful cycle: known threads' current
identities become the baseline, because legacy state cannot identify prior
requests/runs. Legacy queued events retain their original identity and backoff;
newly discovered threads remain eligible. Events already present at migration
cannot be distinguished from previously delivered events and are not replayed. Failed requests retry after 60, 120, 240 seconds, up to an hour.
A process lock prevents concurrent watchers. Corrupt state fails closed instead
of resetting deduplication. Keep the state file when reinstalling.

HTTP delivery cannot guarantee exactly once across an ambiguous timeout or a
crash between remote acceptance and the local state write. Requests include a
stable `x-openbot-delivery-id`: SHA-256 of the compact JSON event identity array above.
Retries reuse that key, including after restart; different request/run identities
get different keys. Identity is passed internally, without adding event data fields.
The receiver must honor the key for end-to-end deduplication. Legacy queued retries
keep the old pair-derived key to avoid changing an already attempted delivery.
Polling still observes only pending requests and the latest run: events that arise
and disappear entirely between snapshots may be missed.
The local sent count includes acknowledged watcher events, not manual tests.

Commands:

- `spectrum notify test`: a fresh real `state=test` event to every enabled target
  with valid credentials, using each target's wire contract; no retries. Prints
  per-target HTTP codes or sanitized not-sent/failure, never response bodies.
  Returns nonzero if any enabled target fails or no target is enabled.
- `spectrum notify status`: launchd/lock status, last cycle, event counts and
  per-target enabled state and Keychain item existence, without retrieving values.
- `spectrum notify install`: write and bootstrap `com.spectrum.notify` in the
  current user's GUI launchd domain, with KeepAlive and RunAtLoad.
- `spectrum notify uninstall`: unload and remove the plist; preserve state/logs.

The agent invokes `~/.t3/spectrum/bin/spectrum notify watch`. Installation records
the current Python executable's directory in PATH for launchd. No additional
packages are required. A future incompatible T3 projection schema produces a
sanitized cycle error and retries without resetting state.

## OpenBot wire contract

The configured receiver is routine `0c73ba87-0b6a-408b-90a7-ba217dc5a4f3`, URL
`https://signal.openbot.run/v1/webhooks/6414c9d7-5747-49e8-853d-50a27d78cce0`.
The URL is read from Keychain, not hardcoded into the sender.

The JSON envelope has `type: "spectrum.t3.thread"`, `occurredAt` equal to the
original event's ISO-8601 `at`, and `data` containing exactly `thread_id`,
`project_id`, `project_title`, `thread_title`, `state`, `at`. No messages or thread
content are included. Pending events keep their original occurrence time.

The sender serializes the envelope once as compact UTF-8 JSON and signs those
exact bytes. Headers:

- `x-openbot-timestamp`: current Unix seconds as decimal text; the receiver
  accepts a 300-second window. Keep the machine clock synchronized.
- `x-openbot-delivery-id`: the 64 lowercase hex characters of SHA-256 of the
  persisted event identity. It stays identical across retries and restarts,
  including legacy queued identities.
- `x-openbot-signature`: `sha256=` followed by lowercase HMAC-SHA256 hex, using
  the signing secret as the UTF-8 key and the bytes of
  `timestamp + "." + delivery-id + "." + exact-body` as the signed message.

Each attempt refreshes timestamp/signature. No Authorization Bearer header is
sent. Only HTTP **200** (duplicate) and **202** (accepted) count as success.
400/401/404/413 and other statuses are not accepted and do not mark the event
sent. As before, unsuccessful deliveries remain pending with exponential
backoff; 503 retries on that same schedule. Persistent rejection requires
operator correction. Timeout remains 15 seconds. Response bodies, signatures,
secret values and exception details are never logged.

## Grok Bot wire contract

Grok Bot receives the event JSON object itself, with `Content-Type: application/json`,
`Authorization: Bearer <secret>` and `Idempotency-Key: sha256(identity)`.
Any HTTP 2xx acknowledges delivery. OpenBot retains the signed envelope above
and accepts only 200/202. Each target retries independently; one target's success
never acknowledges the other target's queue.

## Operations

Keep both Keychain items intact; the code never provisions or removes credentials.
Use secure local input for credentials, never files, prompts or literal command
arguments. A manual test always creates a fresh identity and bypasses watcher
baselining. Verify both items' existence and shape before a production cutover.
Keep the live LaunchAgent's runtime ProgramArguments, PATH, SPECTRUM_HOME and
ignored thread IDs. After updating the canonical checkout, kickstart the existing
agent; reinstall is unnecessary. Future installs preserve existing ignored IDs
and include the two required exclusions.
