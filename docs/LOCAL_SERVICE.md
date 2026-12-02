# Persistent local installation on macOS

This milestone makes Axiom independent of the source checkout and Codex for everyday operation. A per-user LaunchAgent starts it when you log in, keeps it running after an unexpected exit, and runs under your own account. It is available at `http://127.0.0.1:8000` while you are logged in. It does not run before login or while your Mac is asleep.

## Installed layout

| Location | Contents |
| --- | --- |
| `~/Library/Application Support/Axiom/data/` | SQLite database, original PDFs, workspace ownership lock and migration manifest |
| `~/Library/Application Support/Axiom/config/.env` | Private model settings and selected data directory/port |
| `~/Library/Application Support/Axiom/releases/<release-id>/` | Application code, built UI, example PDF, service manager, and an independent Python virtual environment |
| `~/Library/Application Support/Axiom/axiomctl` | Stable service-control command pointing to the installed release |
| `~/Library/Application Support/Axiom/service.json` | Installation metadata, paths and port; no API keys |
| `~/Library/Logs/Axiom/` | Application, HTTP access and launchd bootstrap logs |
| `~/Library/LaunchAgents/local.axiom.research.plist` | Login startup and restart configuration; no API keys |

Data/config/log directories are private to your user (0700); configuration and newly created service files are 0600. The application runs with umask 0077 and only listens on loopback. Nothing is published or opened on your network. No administrator/root access is needed.

Installed releases live outside Desktop because background jobs can encounter macOS privacy restrictions when accessing protected Desktop/Documents directories. Moving or deleting the original source checkout after installation does not remove the installed runtime or research data. The installed Python environment still depends on the base Python installation that created it; reinstall Axiom if a Python/Homebrew upgrade removes that interpreter.

## Install or update

From a prepared source checkout:

```sh
# Build only when frontend code/dependencies changed.
npm run build

# Inspect the exact paths and optionally render the LaunchAgent for review.
.venv/bin/python scripts/macos/service.py plan --write-plist output/launchd/local.axiom.research.plist

# Install the runtime, migrate/verify data, enable startup and start the app.
.venv/bin/python scripts/macos/service.py install --takeover-existing
```

The installer downloads the pinned Python runtime dependencies into its independent environment. Build tools and Node are not required for normal installed operation. The first installation may take a few minutes. No model requests are made during installation.

`--takeover-existing` permits gracefully stopping an existing healthy Axiom development process on the chosen port **only** when its command and working directory identify it as this checkout. Unrecognized port owners are left untouched. Stop other Axiom writers before migrating a custom workspace. To select a different original workspace or port, use `--source-data /absolute/path` and `--port 8123`.

On first installation, the source workspace is selected from `--source-data`, the shell's `AXIOM_DATA_DIR`, the checkout's `.env`, or the checkout's `data/` directory, in that order. SQLite's backup API includes committed WAL records. The copy is checked for SQLite integrity, foreign-key integrity, all table counts, and each referenced PDF's SHA-256. A temporary sibling is published as the new data directory only after verification. Missing/changed PDFs and unrelated non-empty destinations are errors; they are never silently skipped or combined.

**The original workspace is retained as a rollback snapshot.** It is no longer the active database after migration. Do not run a second development server against it and expect its edits to appear in the installed workspace. Later installs preserve the authoritative installed data and existing model configuration rather than reimporting the older checkout snapshot.

Runtime releases are versioned. An installation prepares dependencies before stopping the old app. A failed service activation attempts to restore the prior installed LaunchAgent/configuration/control command; verified research copies are retained. If the very first install fails after stopping a legacy development server, the installer reports failure and retains the original data for recovery. Inspect logs and retry, or explicitly start that legacy workspace with `--data-dir`.

## Daily controls

### Open from Applications

The optional **Axiom.app** launcher opens the existing browser interface. It checks/starts the installed background service first and uses its configured port. The launcher exits after opening your browser; the service continues running. You can drag the application from Finder into the Dock for quick access.

Build and install it from the checkout (requires the macOS Command Line Tools for the native launcher build):

```sh
.venv/bin/python scripts/macos/build_launcher.py
.venv/bin/python scripts/macos/build_launcher.py --existing-bundle output/Axiom.app --install /Applications --open
```

Installation preserves a previous Axiom launcher and refuses to replace an unrelated app with the same name. To install only for your account, use `--install "$HOME/Applications"` instead. The launcher uses the already installed `axiomctl`; it contains no research data, model keys or additional backend runtime. Updating it does not change the running service or your papers.

```sh
AXIOM_CTL="$HOME/Library/Application Support/Axiom/axiomctl"
"$AXIOM_CTL" status
"$AXIOM_CTL" token
"$AXIOM_CTL" rotate-token
"$AXIOM_CTL" set-api-key
"$AXIOM_CTL" migrate-api-key
"$AXIOM_CTL" clear-api-key
"$AXIOM_CTL" restart
"$AXIOM_CTL" logs
"$AXIOM_CTL" logs --follow
"$AXIOM_CTL" stop
"$AXIOM_CTL" start
```

- `status` reports installation/loading/health, process ID, URL, data/config/log locations and record counts. It does not print credentials or rehash the whole PDF archive.
- `token` prints the workspace session token used by `Axiom.app` and browser unlock prompts (`~/.auth_token` in the data directory).
- `rotate-token` generates a fresh session token and restarts a loaded service to invalidate older browser sessions.
- `set-api-key`, `migrate-api-key`, and `clear-api-key` store, move, or remove `AXIOM_MODEL_API_KEY` inside the macOS login Keychain (and strip plaintext copies from `config/.env`).
- `restart` sends SIGTERM so Uvicorn can finish in-flight requests; launchd brings the service back. The command waits for a healthy new process ID.
- `stop` stops the service and disables automatic login startup until `start` enables it again.
- `start` enables login startup and starts an unloaded agent. (`Axiom.app` launches `start --with-auth` so your browser opens with a one-time `#axiom_token=...` fragment.)
- `uninstall` stops/disables the service and removes its LaunchAgent. **It retains research data, model configuration, installed releases and logs.** It is not a data deletion command.

You can also manage the installed service from the checkout using `.venv/bin/python scripts/macos/service.py <command>`. Use the installer from the updated checkout to deploy code changes; restarting alone does not copy new source code into the installed release.

## Logs and diagnostics

- `application.log`: startup/shutdown and application/Uvicorn errors, rotates at 5 MiB with five backups.
- `access.log`: HTTP requests with query-string values redacted (`?<redacted>`), rotates at 5 MiB with three backups.
- `launchd.stdout.log` / `launchd.stderr.log`: early bootstrap output/errors; these diagnostic files do not have automatic rotation in this milestone.

If the page cannot connect, run `axiomctl status`, then inspect `axiomctl logs`. An agent can be loaded but unhealthy—for example, if its interpreter is missing or another process occupies its port. `status` distinguishes loading from a successful health response from the expected Axiom data directory.

Check macOS System Settings → General → Login Items & Extensions if macOS has disabled the background item. The launchd configuration specifies `RunAtLoad`, `KeepAlive` and a 10-second restart throttle. Actual logout/reboot startup should be confirmed after your next normal login; installation verification does not reboot or log you out.

## Data ownership and recovery

Schema v3 adds durable graph display and deletion settings. Existing v1/v2 workspaces receive an additive upgrade with a private pre-migration database snapshot; previous scientific rows remain intact. Updates must use a runtime supporting schema v3. The service installer retains its pre-update snapshot for rollback.

For verified full research snapshots into a signed-in Google Drive for desktop account, use **Backups** in Axiom. See [Google Drive backups](BACKUPS.md) for included files, manual operation, upload-status limitations and restoration.

The foreground runner takes an OS-level exclusive workspace lock before opening the app. A second runner targeting the same data on another port exits with a clear error. Locks are released by the OS on process exit; no stale PID deletion is necessary. Development code that calls `create_app` directly is not a service runner; use a separate explicit development data directory.

On a restart, extraction runs left `running` are marked failed/interrupted under exclusive ownership. They are not automatically retried or charged again. Completed runs, accepted graph records and revision history are preserved. Future database schema versions are rejected instead of silently being reset.

Schema v2 adds projects, overview maps and bibliography indexes through an additive migration. Before upgrading a v1 database, the app creates a private SQLite snapshot in `data/backups/`. Installed service updates create a separate pre-update snapshot; a failed activation retains a failed-start snapshot and restores the previous database, configuration and service files. These snapshots exclude PDF bytes and are not scheduled full backups. For a complete backup, stop Axiom, copy its entire installed data directory to a backup location, then start it again. Preserve model configuration separately if you need it on another machine. A complete stopped-directory backup includes PDFs; JSON graph export alone does not.

Primary design references: [Apple's launchd guide](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/CreatingLaunchdJobs.html), the current Mac's `launchctl`/`launchd.plist` manual pages, and [Python's SQLite backup API](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup).


CPU analysis stores its disposable SQLite/FTS5 cache in `~/Library/Caches/Axiom/analysis-cache.sqlite` for the standard installed data location. `AXIOM_CACHE_DIR` overrides the cache directory. Papers, edited knowledge and extraction audit history stay under Application Support and are part of the durable backup. The analysis cache can be rebuilt and need not be backed up. Stop Axiom before moving/removing the cache database and any `-wal`/`-shm` companions. Old algorithm/model cache versions currently accumulate without automatic pruning. Installation includes a pinned spaCy CPU runtime and English model; it validates that model before switching the service, with no runtime download requirement.


Imported mathematical source is stored under `data/math-sources/<document-id>/`, with checksummed HTML, a structured index and an atomic current-snapshot pointer. These are durable evidence files and belong in a full workspace backup; the migrator copies and verifies them. They are not part of the disposable Library/Caches analysis database. Source download requires an explicit action. Once imported, subsequent offline extraction does not require arXiv access.
