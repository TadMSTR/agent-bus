# Changelog

All notable changes to this project will be documented in this file.

## [0.9.1] — 2026-12-22

Releases ship a wheel (forge task-dispatcher-venv-uv-2026-12 p1). No runtime change.

### Changed

- **Every release carries `agent_bus-<version>-py3-none-any.whl` and `SHA256SUMS`.**
  `release.yml` builds the wheel reproducibly (setuptools hash-pinned by the new
  `build-constraints.txt`, `SOURCE_DATE_EPOCH` set to the tagged commit's time, and a source
  tree extracted from the commit under `umask 022`, so the runner's umask can't change the
  bytes), verifies it against the tag (`METADATA` version, the bare and server-extra installs
  from `ci.yml`), attests its build provenance, and attaches both files to the release. Consumers
  can pin the client by the asset URL with its hash in `uv.lock`, which works under
  `uv sync --no-build` where a git source doesn't. Releases before 0.9.1 have no assets.
- **The workflow no longer creates the release.** githost-mcp's `release` tool writes it right
  after pushing the tag, and the old workflow raced it. `release.yml` now waits up to 5 minutes
  for the authored release; if none appears, it creates a draft with placeholder notes, and it
  never publishes one. A re-run refuses to replace assets whose bytes differ, and runs for one
  tag are serialised.
- `ci.yml` builds the wheel with the same hash-pinned backend as the release. Both workflows pin
  the uv binary's sha256 as well as its version.
- README "Installation": pinning the client from a release, and checking the wheel.

## [0.9.0] — 2026-12-19

Runs from an installed release, not a checkout (forge deploy-standard-2026-11 p6d).

### Changed

- **`cleanup.sh` is now `cleanup.py`**, a stdlib module run as `python3 -I -m cleanup`. A
  shell script isn't a py-module, so the wheel couldn't carry it and cron had to `cd` into a
  checkout to run it. Same variables, defaults and final `done` line; an empty variable still
  means the default (forge's crontab sets all three to `''`); the age test is still
  `find -mtime +N`. It is stricter in two ways: it deletes regular files only and follows no
  symlink, and a retention that isn't a non-negative integer exits 2 before deleting anything.
- **`ecosystem.config.js` names absolute paths and nothing else.** The server runs as
  `/opt/venvs/agent-bus/current/bin/python3 -I -u -m server` (the release `forge-deploy`
  builds), cwd `/opt/venvs/agent-bus`. `-u` because `-I` ignores `PYTHONUNBUFFERED`. The file
  no longer uses `__dirname`, so it can be loaded from a copy with a clean environment.
- **The env file moved out of the checkout**, from `.env` beside the ecosystem file to
  `~/.secrets/agent-bus.env`. Same format and keys. A missing file means an empty
  `NATS_AGENT_BUS_PASSWORD`, which disables publishing.
- README "Installation" describes the wheel install (`uv sync --frozen --no-dev --no-editable
  --extra server` into a new venv per version); MCP clients launch `-I -u -m server`.

### Added

- `tests/test_ecosystem.py` evaluates `ecosystem.config.js` with node, as PM2 does, and pins
  the interpreter, `-I -u -m server`, `interpreter: 'none'`, the cwd and the env file path.
  Nothing loaded the file before PM2 did, so a reverted path or a dropped `-I` went unnoticed.

### Removed

- The `agent-bus-reconcile` and `agent-bus-cleanup` PM2 apps. Cron has run both on forge
  since deploy-standard-2026-11 p4; loading the whole ecosystem file would have run them
  twice.

### Security

- `uv.lock`: filelock 4.2.5 → 4.7.0 (dev-only, through pip-audit's `cachecontrol[filecache]`;
  30 advisories, fixed in 4.3.0). The `server` runtime set is unchanged.

## [0.8.0] — 2026-12-17

### Added

- **Seven event types that live code already emitted** (vikunja#1740), each
  declared cross-agent beside a comment naming its emitter:
  - `deploy.failed`, `deploy.refused`, `deploy.needs_operator`: forge-deploy, through its
    producer outbox. The outbox validator refuses an undeclared type in every
    `AGENT_BUS_STRICT_VOCAB` mode, so from 2026-11-12 on all 158 of these
    were quarantined in `.rejected/` with reason `unknown_event`, and the bus had no record
    of a deploy that stopped. Moving a quarantined file back to its root unchanged now
    drains it once, with its original `ts` and `ingest: outbox`.
  - `task.held`: task-dispatcher 1.10.0 emits it for a security return held for Ted, after
    the `task.approved` that records the status change.
  - `doc-cache.provisional.added` (doc-cache-mcp), and `posture.drift` and `posture.clean`
    (posture-snapshot.py). These reached the log under `warn` only by the unknown-type
    routing; `enforce` would have dropped them.
- `task.held` and `deploy.needs_operator` are high priority: both mean Ted is needed. That
  set only drives the ntfy fan-out, which is off on forge, and only for events that reach
  `fanout()`: those logged through the MCP `log_event` tool or a producer outbox.
  `deploy.needs_operator` arrives by the outbox and would push. task-dispatcher writes
  `task.held` (like `task.dead-lettered`) through `agent_bus_client.log_event`, which
  appends to the log without fanning out, so neither of those two pushes.
- `agent-workspace-scan.py`'s `workspace.alert` is deliberately **not** declared: it is a
  `metadata.workspace_event_type` value, and the bus type that scan logs is
  `workspace.drift` / `workspace.healed`.

### Security

- **Secret scanning in CI** (`.github/workflows/secret-scan.yml`, repo standard B14).
  gitleaks 8.30.1, pinned by version and SHA-256, scans the full history of every branch,
  tag and PR head (`refs/pull/*/head`, which GitHub keeps after a branch is deleted) on push
  to main, on each PR and weekly. `tests/check_gitleaks_gate.py` runs first and fails the
  job unless the workflow fetches every PR head and its scan step is exactly the one the
  probe runs. Outside that step the workflow is checked as text: a line holding `GITLEAKS_*`
  or `working-directory`, or an `if`, `continue-on-error` or `shell` key at the start of a
  line, is refused; a quoted key, a key in a flow mapping (`{if: false}`) or a name
  assembled in shell is not seen. The probe also requires that `.gitleaks.toml` holds only
  the shapes it accepts (the default rules, none disabled or redefined; allowlists scoped to
  this repo's own rules, an exact fixture value under `tests/`, or an exact rotated value in
  the commits that hold it, one line or multi-line with `\n`; table and key names spelled
  exactly), and prints each exemption by scope and length, never its value. Those checks
  reject a table of known-bad configs and workflow edits and accept a table of good configs.
  No commit in history may carry gitleaks' inline allow comment and no `.gitleaksignore` may
  exist. The scan passes `--text` to `git log`, so a path `.gitattributes` marks `-diff` or
  `binary`, or a file git reads as binary, is still scanned, unless its path is on gitleaks'
  default allowlist (images, PDFs and similar; see the workflow header). Content stored in
  Git LFS is not scanned: history holds only its pointer. Every planted synthetic credential
  (in history only, under `tests/`, in a merge resolution, under a `-diff` or `binary`
  attribute, in a file holding a NUL byte, and one per homelab rule) turns the scan red
  while the real tree stays green.
- **CodeQL** (`codeql.yml`, F3) for `python` and `actions`, `security-and-quality`, weekly
  as well; **OSSF Scorecard** (`scorecard.yml`, F4), results published; **CODEOWNERS** (F2).
- **Dependabot** (`.github/dependabot.yml`, F11/F10): `uv` (pyproject.toml and uv.lock
  together; dev tools grouped by name; majors ignored, as fastmcp and mcp are capped) and
  `github-actions` (codeql-action's three subpaths move as one group). Explicit PR limits.
- `.gitignore` covers `*.key` and `*.pem` (B6).
- **`.gitleaks.toml` no longer exempts default-rule findings.** Its global allowlist covered
  every rule and held `\$\{.*\}`, which excused a private key whose body contained `${`
  (measured, gitleaks 8.30.1). The placeholder allowlist now applies to the three homelab
  rules only (`targetRules`), and the `${…}` entry is gone.
  One more scoped entry exempts the ntfy rule in commit `43c7b0d` only: it is public as PR
  #1's history, which the owner cannot remove, and holds an internal hostname, not a
  credential.
- `release.yml` has a top-level `permissions: contents: read` (F6); its job keeps
  `contents: write`.
- Coverage floor raised from 80 to 92, the total measured on 2026-12-16 (92.50%) rounded
  down, with the measurement and date recorded above `fail_under` (F8).

## [0.7.2] — 2026-11-15

Dependency release. No application code changed.

### Security

- **dnspython 2.9.2** (CVE-2026-128089). The `server` extra now floors `dnspython>=2.9.2`
  and `uv.lock` pins 2.9.2 (was 2.9.1). No request reaches dnspython; the floor keeps a
  re-resolve from keeping the vulnerable release.
- **opentelemetry-api floor raised to `>=1.45.2`** (CVE-2026-126360). The lock already
  pinned 1.45.2; the floor now matches, for an install that re-resolves.

### Changed

- **The release workflow no longer uses a third-party action.** `release.yml` pinned
  `softprops/action-gh-release` at a SHA whose comment named v2.2.1, but the SHA was the
  v2.0.8 tag. The step now runs the runner's own `gh release create --verify-tag`, and
  does nothing if the release already exists. The release notes still point to this file.

## [0.7.1] — 2026-11-09

### Changed

- The freshness window for `sig_v >= 2` signatures, `AGENT_BUS_SIG_MAX_AGE`, now defaults to
  **120 s** (was 300 s). The variable still overrides it. scoped-mcp 1.22.0's signing hook
  emits `sig_v: 2` with `sig_ts` and `sig_nonce`, so the window is now live: with
  per-process nonce sets, it is the replay bound that holds across every agent-bus process
  (vikunja#434). In `warn`, the default, a stale or replayed signature is logged and
  accepted, as before; `enforce` rejects it. AGENTS.md and the README state the guarantee
  with the new value. `.env.example` now sets 120 as well; a deployment copied from the
  old example kept 300 explicitly.

## [0.7.0] — 2026-11-01

### Added

- `reconcile.py` collapses a directory three or more levels below `artifacts/` that contains
  a `.reconcile-ignore` file to one event: the marker itself is logged (`Ignored tree: <dir>`), and its siblings and everything
  below are not. Whoever writes a scratch tree drops the marker in its root; there is no
  path-pattern list. It is checked on every scan, so a marker added after the files still
  collapses them. A marker's placement is announced once, by path and inode
  (`.reconcile-markers.json`), not by mtime, so a backdated, renamed-in or dangling-link marker
  is still logged; files added under it later are not. A marker is honoured only three or more
  levels below `artifacts/` (an audit prep dir is exactly three): one at depth 0-2 (the root,
  a category dir, or a dir directly under one such as `audit-requests/<build>/`) is logged as
  `Marker not honoured: <dir>` once a day and its tree is scanned as usual. Depth is the only
  test, so a deeper marker is honoured anywhere, an archived build's dir included. The markers state is writable
  by every agent's uid, so a key written into it by hand hides a tree with no event; that is
  an accepted residual of the shared uid. One audit prep dir used to log about 40
  `artifact.untracked` events, one per batch, view and patch file.

- Vocabulary: `subagent.started` and `subagent.stopped`, emitted by a managed Claude Code hook,
  `subagent-lifecycle-log.py` (Claude Code `SubagentStart`/`SubagentStop` hooks) with the
  subagent's type and id and the parent session, never its prompt or output; and
  `subagent.write_denied`, emitted by `subagent-write-scope-hook.py` when a scoped subagent
  edits outside its assignment. All cross-agent.

- Vocabulary: `audit.baseline.completed`, emitted once per pre-audit pass by the
  `security-baseline` skill with the build, round, side, verdict counts and the kb-checkers'
  usage totals (host-forge-scripts `audit-round-ledger.py --summary`). Cross-agent
  (audit-workflow-2026-11 p2).

### Fixed

- `reconcile.py`: a directory the walk can't read is printed to stderr and the run exits 1
  without moving the cursor, so it is retried next run. Before, it read as empty and the
  cursor moved past it.
- `reconcile.py`: a file name that isn't valid UTF-8 is logged with its bad bytes escaped as
  `\xNN`, and a literal backslash is doubled so no two names log the same path. It used to
  fail every run and hold the cursor until someone removed it.
- `reconcile.py` reads `.reconcile-markers.json` only if it is a regular file of at most
  4 MiB, and writes its temp file without following links. A FIFO there used to hang the run.
  A state file that exists but is refused is reported on stderr.
- `reconcile.py`: a marker removed between the walk and its check now fails the run and holds
  the cursor, so the files beside it are scanned next run instead of being passed over.

## [0.6.0] — 2026-10-30

Locked dependencies. The deployed venv is built from `uv.lock`.

### Added

- Vocabulary: `workspace.edit_denied`, emitted by host-forge-scripts'
  `workspace-policy-hook.py` for every agent file edit the workspace policy refuses or,
  in log-only mode, would refuse. Cross-agent.
- `uv.lock`, committed. It is the server's dependency contract: the deploy builds a fresh
  venv with `uv sync --frozen --no-install-project --extra server --python
  /usr/bin/python3.13` (README "Installation").

### Changed

- **`requirements.txt` is deleted.** It was the PM2 service's install contract and the
  `server` extra mirrored it by hand. The lock replaces both roles.
- `requires-python` is `>=3.11`, matching the CI matrix and both client consumers. With
  3.10 allowed, the lock carried a second resolution that a 3.13 audit never saw.
- Security floors in the `server` extra: `fastmcp>=3.4.10`, `mcp>=1.30`,
  `cryptography>=50.0`, `anyio>=4.14.2`, `opentelemetry-api>=1.45.1`, `starlette>=1.3.1`,
  `python-multipart>=0.0.31`, `h11>=0.16.0`, `pyjwt>=2.15.0`. The pyproject comment names
  the packages held only by the lock.
- `build-system.requires` pins `setuptools==84.2.1`; the lock does not cover build
  dependencies.
- CI installs from the lock (`uv sync --frozen`), audits the locked runtime and dev sets
  with a pinned pip-audit, runs `uv lock --check`, and adds a gating `latest` job that
  tests the newest allowed versions, on every push and weekly. The bare-wheel check is
  unchanged; the server-extra import check now installs the locked set. Actions moved to
  `actions/checkout` v7.0.1 and `actions/setup-python` v7.0.0, pinned by SHA, with
  `persist-credentials: false` everywhere, including the release job that holds
  `contents: write`.
- README "Installation" is a script that stops on the first failed check. It removes
  bytecode and tool caches from the checkout, then refuses anything left besides the venv
  and `.env` files, because the service runs from the checkout and ignored files are not in
  a plain `git status`. It confirms the venv matches the lock with `uv sync --check`.
- `.gitignore` covers `.env.*` (keeping `.env.example`) and matches core dumps as
  `core.[0-9]*` rather than `core.*`.

### Notes

- v0.6.0 is the first locked release. task-dispatcher and task-queue-mcp pin agent-bus by
  commit (`41c1ade`) for the client path, which has no dependencies, and are unaffected.

## [0.5.0] — 2026-10-16

Lifecycle events emitted by their owners. Build plan
`operator-panel-2026-09-p3-lifecycle-events`, Phase 1.

### Added

- **Producer outboxes (`outbox.py`).** Producers that cannot reach the chained log write
  one JSON file per event into an outbox, and the process holding
  `.outbox-drain.lock` validates and appends them through `event_log.append_event`.
  Refused files go to `<root>/.rejected/` with a reason; nothing is dropped silently.
  The outbox id is the bus event id, so a crash between append and delete does not
  double-log. Configured with `AGENT_BUS_OUTBOXES` (roots and a per-root source
  allowlist) and `AGENT_BUS_OUTBOX_INTERVAL`. See README "Producer Outboxes".
- `get_status().outboxes`: per-root pending count, oldest pending age and rejected count,
  read live from disk, plus the drainer's heartbeat.
- Vocabulary: `task.submitted`, `task.pending-approval`, `task.started`,
  `task.workflow-started`, `task.cancelled`, `task.parked`, `task.unparked`,
  `task.amended`, `task.requeued`, `task.dead-lettered`, `run.started`, `run.ended`,
  `hitl.requested`, `hitl.approved`, `hitl.refused`, `hitl.closed`, `build.step`,
  `coderabbit.state`. `task.dead-lettered` is high-priority.

### Security

- The drainer works relative to a pinned descriptor per root, so a producer cannot steer
  it outside its root: no symlinked `.rejected` or `.reason`, and no swapped root
  (security audit F-01 High, F-02 Medium; reproduced, then fixed with tests that fail
  before the fix). Listing, status and quarantine are bounded (F-03). One malformed file
  can no longer stall a root, and NaN/Infinity and deep nesting are refused (F-04).
  Duplicate ids are logged (F-09).
- Security re-check round 2:
  - A failed `.rejected` mkdir, or any quarantine error, no longer aborts the cycle
    (R2-01).
  - The budget is shared per root with a rotating start, and entries that cannot be
    moved are skipped for 10 cycles, so one producer cannot starve the roots after it
    (R2-02).
  - The quarantine is counted once per root per cycle, and drops are reported per root
    (R2-03).
- Security re-check round 3:
  - A valid file that was appended but could not be deleted (for example, a read-only
    root) is never appended twice. Its id is pinned until the file is gone, instead of
    relying on the recent-id window, which it could age out of or lose on a restart
    (R3-01, Info).

### Fixed

- A bounded scan drains the oldest outbox files first. It used to sort only the entries
  the directory listing returned first, so a backlog larger than the window could drain
  in arbitrary order (CodeRabbit CR-03).

### Deprecated

- `task.dispatched` has no emitter after this release's producers ship. It stays
  declared for the records already on disk.
- `task.workflow_started` (vikunja#553): declared for one more release beside
  `task.workflow-started`, then removed.

### Changed

- `log_event`'s post-append notifications moved into `fanout()`, shared with the drainer.

## [0.4.0] — 2026-08-29

Two failures of the same kind: a thing that was configured, reported healthy, and was
not happening. Build plan `agent-workflow-interop-2026-08`, Phase 5.1 and 5.0 d;
vikunja#560 and #561.

### Fixed

- **An unknown `event_type` is no longer silently diverted (vikunja#560).** `log_event`
  never validated the type. An unrecognised one kept the caller's `scope` argument and
  landed wherever that pointed, so `task.workflow_started` reached the cross-agent log
  for months purely because every caller happened to leave `scope` at its default — one
  caller passing `scope="session"` would have filed it where no
  `query_events(scope="cross-agent")` and no federation would ever look again.

  `resolve_scope` now sends an **undeclared** type to the cross-agent log regardless of
  what the caller asked for. Unknown means "nobody has decided where this belongs", and
  the answer to that is the visible file.

- **NATS publishing goes through JetStream, so a missing stream is an error
  (vikunja#561).** The publisher used core `nc.publish()`. A core publish to a subject
  no stream matches *succeeds* and the message is discarded — and the next line
  incremented `published`. Measured on forge 2026-08-28: the server had **zero streams**
  while every counter in `get_status` reported months of clean publishes. agent-bus had
  been federating into a void and no health surface could say so.

  `js.publish()` waits for a PubAck and raises when none comes, so `published` now
  counts events **accepted by a stream**. There is deliberately no fallback to core
  publish; a fallback would restore the silent discard together with the false success.

- **The README named a subject the code does not publish to (vikunja#562).** It said
  events go to `agent-bus.{hostname}.events` and that the stream should capture
  `agent-bus.>`. The code has always used `events.agent-bus.{hostname}`, and `nats.conf`
  grants this user `publish: ["events.>"]` — so the documented subject was not merely
  unmatched, it was unauthorised. A stream built from those instructions would have
  existed, reported a healthy `jsz` count, and retained nothing.

- **The federation loop gates on `deliverable`, not `connected`.** Connected-with-no-
  stream is the state the server was actually in; advancing the cursor through it marks
  discarded events as delivered and makes a recoverable outage permanent.

### Added

- **`AGENT_BUS_STRICT_VOCAB`** — `off` | `warn` | `enforce`, default `warn`. Mirrors
  `AGENT_BUS_VERIFY_SIGNATURES` in shape and default. `warn` logs and accepts; `enforce`
  rejects (the MCP tool returns `{"logged": false, "error": …}`, the Python client raises
  the new `VocabularyError`). An unrecognised value is treated as `warn`, never as `off`
  — a typo in a policy variable must not silently disable the policy.

  **Both writers are gated.** The check lives in `event_vocab.py` and runs in `server.py`
  *and* `agent_bus_client.py`. task-dispatcher — the emitter whose undeclared
  `task.workflow_started` is the worked example above — writes through the client, so a
  gate only in the MCP server would have left exactly the caller it was built for
  ungated.

- **`SESSION_EVENTS`**, a declared session vocabulary: `tool.called`, `workspace.drift`,
  `workspace.healed`. Without it, "unknown routes cross-agent" would redirect the 17,145
  `tool.called` events in the live session corpus into the cross-agent log — fixing a
  silent divert by adding a loud one.

- **Seven event types declared** after reconciling the sets against the live corpus:
  `tracker.ticket.created`, `config.proposal.countersign_requested`,
  `config.proposal.countersigned`, `agent-workflow.changed`, `update.cycle.completed`,
  `compact_qc.complete`, `rollover_qc.complete`. Each has an emitter that names the
  string. Roughly forty further types in the corpus were left **undeclared on purpose**,
  because several are drift rather than vocabulary (`build.complete` beside
  `build.completed`, `plane.ticket.*` from a tracker retired in July). Declaring a typo
  turns this gate into a rubber stamp. This is also why **`enforce` is not yet reachable
  on forge** and `warn` ships as the default.

- `get_status` reports `vocabulary.strict_mode` and the size of each set, and the NATS
  publisher's stats gained `subject`, `stream`, `stream_error` and `deliverable`. A
  `published` count above zero next to a null `stream` is the exact contradiction a bare
  counter could not express.

- The stream is resolved from the server **by subject**, not by name, and re-resolved
  while running. A name lookup would have reported healthy against a stream matching
  nothing this server sends — the #562 bug wearing a health check. Re-resolution is what
  lets a stream created out of band (as sysadmin did in Phase 5.0) start working without
  an agent-bus restart.


## [0.3.1] — 2026-08-28

Makes the client installable without the server. Tracked as vikunja#550; shipped so
`task-dispatcher` can declare a working dependency on this package.

### Fixed

- **`pip install agent-bus` no longer drags in `fastmcp`, `cryptography` and `nats-py`.**
  `[project] dependencies` hard-required all three. The client path — `agent_bus_client`
  → `event_log` → `event_vocab` — imports none of them and is stdlib-only, but any caller
  that wanted `log_event()` had to install a web framework, an X.509 stack and a message
  broker client to append a line to a JSONL file. The three moved to a new `server`
  optional extra; `dependencies` is now empty.

  This is what blocked the real fix downstream. `task-dispatcher` wraps its client import
  in `except ImportError` and degrades to a no-op logger, so the cost was not an install
  failure anyone would notice — it was five event types silently missing from the signed
  audit trail while the dispatcher reported clean runs.

### Added

- `tests/test_client_is_dependency_free.py` — imports `agent_bus_client` and logs two
  chained events in a child process where `fastmcp`, `cryptography` and `nats` are made
  unimportable by a meta-path finder. It tests the *import graph*, not the environment:
  the dev environment installs the server extra, so a check for "is fastmcp installed"
  would be vacuous here and would go green right up until a caller's machine broke. A
  second test asserts the blocker itself still fires, because a finder that quietly
  stopped matching produces exactly the same green as a clean graph.
- CI `build` job installs the bare wheel with **no extras** and imports only the client
  modules. That covers the case the test above cannot: a server dependency reappearing
  in `[project] dependencies`. Conversely the test covers what the job cannot — a new
  import of something that happens to be installed for an unrelated reason. Both are
  needed; neither is redundant.
- `client` extra, empty by design, so callers can depend on the client path by name.
- `task.workflow_started` added to `CROSS_AGENT_EVENTS`. task-dispatcher has emitted it
  from its Temporal branch since v0.9.x and it was never in the set. It still reached the
  cross-agent log — but only because every caller leaves `scope` at its `"cross-agent"`
  default and `resolve_scope` returns that default for unknown types. The routing was
  incidental rather than declared, and one caller passing an explicit scope would have
  diverted it into the session file silently. **No behaviour change today**; this makes the
  existing behaviour intentional. Found by the call-site parity check in task-dispatcher's
  new emitter test, which also established that the dispatcher emits *six* event types, not
  the five that vikunja#550 and the build plan both counted.

### Changed

- CI `test` job installs `.[dev,server]`. `conftest.py` imports `server` at module scope,
  so `.[dev]` alone now collects nothing.
- `pyproject.toml` records, in a comment, that `requirements.txt` is the live PM2
  service's install contract and `[server]` only mirrors it. The two files were already
  separate; this release widens the gap, and an undocumented divergence is how a later
  switch to `pip install .` produces a server with no dependencies.

### Not changed, deliberately

- **`requirements.txt`.** The PM2 service runs `server.py` from this source tree
  (`ecosystem.config.js`: `script: server.py`, `interpreter: venv/bin/python3`) and
  `agent-bus` is not installed as a distribution in its own venv at all, so
  `[project] dependencies` is not its contract and emptying it cannot affect the running
  process. Verified at the runtime layer before this change shipped; an earlier draft of
  the plan wrongly called for a coordinated redeploy.

## [0.3.0] — 2026-08-19

Hardening pass plus the repo-standard backfill. Tracked as vikunja#433; also closes
vikunja#432 (federation cursor) and vikunja#431 (steward credential, deployed separately).

### Security

- **The NATS credential is no longer passed on the command line.** `emit_nats()` shelled
  out to `nats pub --server … --user … --password <plaintext> …`, once per event, so the
  password was continuously readable by any local user via `ps` / `/proc/*/cmdline`. It is
  now a `connect()` keyword argument to `nats-py`. **The previous credential must be
  treated as compromised and rotated** — removing it from argv does not undo the exposure.
- **`AGENT_BUS_VERIFY_SIGNATURES=enforce` now enforces something.** It previously returned
  "valid" when the source was absent from the key registry, when the event carried no
  signature at all, and when the registry entry had no pubkey — so only a *badly* signed
  event was ever rejected, which is not a case an attacker produces. `enforce` now rejects
  unsigned events and events claiming an unregistered source. `warn` is unchanged.
- **Replay rejection for `sig_v: 2` signatures.** A captured event replayed verbatim
  carries a valid signature, so signing alone cannot stop it. Signers declaring `sig_v: 2`
  must include `sig_ts` and `sig_nonce` in `metadata` (already covered by the canonical
  payload); both are enforced, with a freshness window set by `AGENT_BUS_SIG_MAX_AGE`.
  Version-1 signatures remain valid but cannot be replay-checked — the signer lives in
  scoped-mcp and is updated separately.
- **`get_status` no longer leaks URL userinfo.** `_strip_qs` dropped the query and
  fragment but kept `netloc`, so `nats://user:pass@host` was returned intact to any
  calling agent. Userinfo is now stripped too. (v0.2.0 advertised this leak as closed.)

### Fixed

- **Nonce eviction no longer lets an attacker choose what gets evicted** (security audit
  2026-08-19, Low). Eviction was insertion-order FIFO against a 4096-entry bound, so a party
  able to submit signed events could flood distinct nonces to push one specific legitimate
  nonce out and then replay that event inside the still-open freshness window. Entries are
  now pruned once they age out of `AGENT_BUS_SIG_MAX_AGE`, which puts eviction under the
  clock rather than under submission volume, and the cap is raised to 16384 as a pure memory
  backstop. Reaching that cap still drops the oldest entry — failing closed instead would be
  worse, since a rejected event is never appended at all, so a flood would destroy audit
  records rather than merely widen a replay window — and it is now logged rather than
  silently degrading the control.
- **Federation no longer replays the entire event history every cycle.** The cursor held a
  single `(file, offset)` pair while the loop iterated all ~70 daily files, so every file
  that was not the cursor's file restarted at offset 0 — roughly 2,700 events republished
  per cycle, one subprocess each, and `save_cursor()` only ran after the whole loop, which
  is why the cursor appeared frozen. Replaced with a per-file offset map (cursor version 2)
  that skips completed files. A version-1 cursor is migrated on load, treating every file
  older than the recorded one as fully federated so the migration cannot itself replay.
- **Federation runs in exactly one process.** `federation_loop` is started from the FastMCP
  lifespan, so it ran in the PM2 service *and* in every scoped-mcp stdio child — each
  replaying the whole corpus and racing the others' read-modify-write on the shared cursor
  file. Processes now contend for an `fcntl.flock`; the holder federates and the rest retry.
- **The hash chain is sound across processes.** `_append_lock` was a `threading.Lock`, but
  8+ separate processes write these files. Appends now hold an `fcntl.flock` across the
  whole read-last-line → write → fsync sequence.
- **All three writers chain.** `agent_bus_client.py` and `reconcile.py` appended with no
  `prev_hash` and no lock, so `verify_chain` reported breaks during entirely normal
  operation and the tamper-evidence claim did not hold. Both now write through
  `event_log.append_event()`.
- **`agent_bus_client.py` no longer carries a stale copy of the event vocabulary.** It was
  missing the seven types added in PR #5 (`preflight.*`, `build.*`, `deploy.*`,
  `security.finding`), so non-MCP callers logging `build.completed` landed in the *session*
  log — invisible to `query_events(scope="cross-agent")` and never federated. Both writers
  now import `event_vocab`.
- **`verify_chain` no longer double-subtracts.** `verified = total - chain_breaks -
  sig_failures - unsigned_events` counted an event that was both unsigned and chain-broken
  twice, and could return a negative count.
- **The federation loop no longer blocks the event loop.** It was `async` but called
  `subprocess.run()` synchronously per event, stalling everything else for the duration of
  the replay. Publishing is now an enqueue, and the file walk runs via `asyncio.to_thread`.
- **`build-backend` was not a real setuptools backend.** `setuptools.backends.legacy:build`
  does not exist, so `pip install -e ".[dev]"` — the command AGENTS.md tells you to run —
  failed. Corrected to `setuptools.build_meta`.

### Added

- `nats_publisher.NatsPublisher` — one background thread, one asyncio loop, one persistent
  connection, and a bounded queue. Replaces a process spawn per event on the hot path of
  every `log_event()` call. Publishing never blocks and never raises; the JSONL write stays
  authoritative. Publisher counters are exposed via `get_status`.
- `event_log.py` — the single append path (flock, chaining, fsync) shared by all writers.
- `event_vocab.py` — the single definition of the event vocabulary.
- Per-cycle federation caps (`AGENT_BUS_FEDERATION_MAX_EVENTS`,
  `AGENT_BUS_FEDERATION_MAX_SECONDS`) so a future cursor reset degrades to slower
  catch-up rather than an 18-minute blocking cycle, plus `AGENT_BUS_FEDERATION` and
  `AGENT_BUS_FEDERATION_INTERVAL`.
- `nats-py` is now a real dependency. AGENTS.md had claimed it was one since May.

### Changed

- **CI actually runs the test suite.** The test job was
  `python -c "import server; import reconcile; import agent_bus_client"`, and
  `pip install -r requirements.txt` does not install pytest — so `tests/test_server.py`,
  added in PR #5, had never once executed in CI. CI now installs `.[dev]` and runs `ruff
  check`, `ruff format --check`, and `pytest` with coverage, and a new job builds the
  wheel and imports it. That build step is why the invalid backend went unnoticed since May.
- Test suite grown from 18 to 147 tests; coverage floor of 80% enforced in CI.
- `_last_line()` seeks from the end instead of reading the whole file on every append —
  it was O(n²) across a day, on the hot path for all seven agents.
- AGENTS.md rewritten from the code. It listed `structlog`, `nats-py` and `httpx` as
  dependencies when none were, described federation as syncing events *from* remote hosts
  when it only publishes, described `reconcile.py` as a chain-integrity auditor when it
  scans the artifacts directory, and omitted `NATS_AGENT_BUS_PASSWORD` and
  `AGENT_BUS_VERIFY_SIGNATURES` entirely.
- `ruff` (line-length 100, `E,F,W,I,UP,B,SIM,RUF`) and `[tool.coverage]` added.

### Deviations from the repo standard, accepted rather than fixed

- **Flat layout** instead of `src/<package>/`. Moving it would break every import path plus
  `ecosystem.config.js` and `conftest.py`'s `sys.path` insert, for a repo of this size.
- **Stdlib `logging`** instead of structured logging.

### Note

v0.2.0 was written to this changelog on 2026-05-26 but never tagged, so `release.yml` never
fired for it. The entries between it and this release — PR #5's test suite and vocabulary
expansion, `AGENT_BUS_VERIFY_SIGNATURES`, SECURITY.md, AGENTS.md, and PR #6's NATS
authentication fix — shipped unreleased and are covered here.

## [0.2.0] — 2026-05-26

### Added

- **Hash chaining** — each event written by `append_event()` includes a `prev_hash` field
  (SHA-256 of the previous JSONL line). Establishes a tamper-evident chain across all log
  entries in a file.
- **Threading lock** — `append_event()` acquires `_append_lock` before reading the last
  line and holds it through the `open().write().fsync()` sequence. Prevents concurrent
  write corruption under multi-threaded FastMCP.
- **Signature verification** (`_verify_signature`) — verifies ed25519 signatures on
  incoming `log_event` calls against a per-source key registry at
  `~/.claude/comms/agent-keys.json`. Defaults to `warn` mode (log and accept); set
  `AGENT_BUS_VERIFY_SIGNATURES=enforce` to reject invalid signatures.
- **`verify_chain` tool** — walks a JSONL log file and returns `{total_events, verified,
  chain_breaks, sig_failures, unsigned_events}`. Useful for post-incident integrity checks.
- **Key registry in `get_status`** — `get_status()` now returns `signing.registered_agents`
  and `signing.verify_mode`.

### Security

- **URL query string stripping in `get_status`** — integration URLs (ntfy, webhook) are
  stripped of query parameters before being returned, preventing embedded auth tokens from
  leaking to callers.
- **`date` parameter validation in `verify_chain`** — date is validated against
  `\d{4}-\d{2}-\d{2}` before use in filename construction, preventing path traversal.

### Dependencies

- `cryptography>=41.0` added to `requirements.txt` (used by `_verify_signature` for
  ed25519 public key verification).

## [0.1.0] — 2026-04-20

### Added
- `AGENT_BUS_COMMS_DIR` env var — base directory for logs, artifacts, and cursors is now
  configurable (default: `~/.claude/comms`). Propagated to `server.py`, `reconcile.py`,
  `cleanup.sh`, and `ecosystem.config.js`.
- `AGENT_BUS_CROSS_AGENT_RETENTION_DAYS` and `AGENT_BUS_SESSION_RETENTION_DAYS` env vars —
  log retention periods are now configurable in `cleanup.sh` (defaults: 90 and 30 days).
- `AGENT_BUS_WEBHOOK_URL` and `AGENT_BUS_WEBHOOK_EVENTS` env vars — fire-and-forget HTTP
  webhook support; POSTs event JSON on matching event types (`*` fires on all events).
- `get_status` MCP tool — returns current server configuration and health: configured paths,
  active integrations (NATS/ntfy/webhook), log date range, and today's event count.
- `agent_bus_client.py` — direct JSONL writer for non-MCP callers (PM2 cron jobs, task
  dispatchers); uses the same event schema as the server.
- GitHub Actions CI workflow — import smoke test on Python 3.11/3.12/3.13 plus `pip-audit`
  dependency security audit.
- CI badge in README.

### Changed
- README: added optional components table (NATS, ntfy, webhook), full environment variables
  reference table, `get_status` tool documentation, real clone URL, updated storage layout
  to reference `$AGENT_BUS_COMMS_DIR`.
- Removed Helm-specific language from code comments.

### Fixed
- Upgraded `fastmcp` from 3.1.0 to 3.2.4 to resolve CVE-2025-64340 and CVE-2026-27124.
