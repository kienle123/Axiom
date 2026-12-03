# Google Drive backups

Axiom can save full research snapshots to **Google Drive for desktop** on macOS. The working database stays in local Application Support. No Google API key, OAuth client or model service is needed; the installed Drive app uses its existing signed-in account.

## Create a backup

1. Open Google Drive for desktop and make sure your account's **My Drive** is available in Finder.
2. In Axiom, select **Backups** in the top bar.
3. Choose the Google Drive account and select **Back up now**.
4. Wait for **Backup saved and verified**, then check Drive for desktop to confirm cloud upload has completed.

Completed archives are named `axiom-<UTC timestamp>-<unique ID>.zip.enc` in **My Drive → Axiom Backups**. Archives are encrypted client-side by Axiom (`AXENC1`: AES-256-CBC + HMAC-SHA256 with PBKDF2-SHA256 key derivation) before being written to Google Drive's sync folder. Axiom verifies the local archive; it cannot confirm server upload, remaining Google storage quota or access from another computer. If Drive is offline or paused, the local archive may still be waiting to upload. Axiom never moves the active database into a synced folder.

Backups are manual. Each is a complete snapshot, with a separate copy of every paper. Previous archives are kept; there is no automatic retention, deletion or scheduling. Allow temporary local disk space for the staged library and ZIP as well as the destination copy. This is backup and recovery, not synchronization or collaborative editing.

## Contents and consistency

- `knowledge.sqlite`: all graph records, papers' parsed text, pending/rejected proposals, projects, map positions/connections, citations, extraction records, revision history, node names/summaries, collapsed views and recoverable graph deletions.
- `documents/`: every original PDF referenced by that database snapshot.
- `math-sources/`: saved source mathematics for those papers, including historical source snapshots.
- `manifest.json`: format version, UTC creation time, table counts and SHA-256/size for every archived file.

SQLite's online backup API captures committed data, including WAL contents, while Axiom remains usable. Edits committed after the database snapshot belong in the next backup. A captured unfinished extraction stays unfinished in the archive; the normal runner marks it interrupted if that snapshot is restored. No model request is retried automatically.

The snapshot is converted into a standalone database and checked for integrity, foreign keys and every referenced PDF checksum. Source-math files are checked before/after copying; a changing source import aborts the attempt rather than publishing an inconsistent archive. The ZIP is checksum-verified locally, copied to a unique temporary destination, verified again and renamed to its final name. A failed copy does not replace earlier archives. Do not use a `.partial` file as a backup.

Credentials and `.env` files, application/runtime files, logs, analysis caches and older internal database backups are excluded. Backups are encrypted client-side before touching `CloudStorage`: either with an explicit one-off passphrase entered in the UI (at least 12 characters), `AXIOM_BACKUP_KEY` in the environment, macOS Keychain (`axiomctl set-backup-key`), or an auto-generated workspace key (`axiomctl backup-key`). Record or export your recovery key separately if restoring onto a new Mac.

## Verify or restore

Download the completed `.zip.enc` archive (or a legacy `.zip` archive) from Drive and make it available locally. From an Axiom checkout with Python dependencies installed:

```sh
.venv/bin/python scripts/ops/backup_workspace.py /absolute/path/to/axiom-backup.zip.enc \
  --key-file /absolute/path/to/backup-key.txt

# Verify and extract into a NEW directory; existing directories are refused.
.venv/bin/python scripts/ops/backup_workspace.py /absolute/path/to/axiom-backup.zip.enc \
  --extract-to /absolute/path/to/restored-axiom-data
```

When `--key-file` is omitted, the restore CLI checks `AXIOM_BACKUP_KEY`, macOS Keychain, optional `--data-dir` `.backup_key`, or prompts interactively for your passphrase.

Extraction checks file hashes, database integrity, foreign keys, table counts, PDFs and source pointers before publishing the new directory. The tool never replaces the working library. A checksum detects accidental damage; it does not establish that an archive came from a trusted source.

To try the recovered library without changing the installed one, run it on a separate port:

```sh
sh scripts/ops/run-local.sh --data-dir /absolute/path/to/restored-axiom-data --port 8002
```

To replace an installed library, stop Axiom using the [service controls](LOCAL_SERVICE.md), retain its current data folder under a different name, and place the verified restored folder at `~/Library/Application Support/Axiom/data/`. Restart Axiom and check the papers and graphs before removing any retained copy. Never overwrite an open database. Restore model configuration separately; credentials are intentionally absent from the archive.

See [SQLite's online backup documentation](https://www.sqlite.org/backup.html) and [Google Drive for desktop settings](https://support.google.com/drive/answer/13470231).
