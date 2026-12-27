# Catalog, monitoring, Kobo patcher and operations

## Shared catalog and reading progress

`/` shows the deduplicated books most recently added by any user. `/catalog`
searches title, subtitle, author, series, ISBN and description through SQLite
FTS5. Catalog metadata is shared; personal files, downloads, Kobo shelves and
reading progress remain entitlement-scoped.

BookFlow keeps the current reading state and up to five recent precise positions
per account and edition. A newer timestamped action may move progress backward.
A completed book leaves "currently reading". Paired Kobo devices exchange the same
state at `GET/PUT /api/kobo/<token>/v1/library/<book-id>/state`.

## Personal shelves and series

In **My library**, combine a search with file availability, format, reading
status and sort order. Save up to 50 named filters per user. Reopen a shelf
to apply its filters to the current library. Only the owner sees a saved
shelf. See [Kobo collections](kobo.md#smart-shelves-and-kobo-collections) for
the optional one-way projection onto an e-reader.

After a book reaches 100%, Home suggests the next known volume by the same
author in the same series. Fractional volumes count. Missing volume numbers
and ambiguous titles leave the series visible without guessing. If an enabled
provider supports series monitoring, the reader can follow the series. Hiding
a suggestion applies to that reader and finished volume. Kobo Discover shows
only suggestions with an imported file. No request is created by browsing.

## Author and series monitors

Open Library declares author-monitor support. Hardcover declares author and
series support and requires its normal API configuration. Scans are durable,
retry after process restarts, run daily with jitter, and deduplicate provider
books, requests and request processes. `notify`, `request`, and authorized
`auto_acquire` actions are supported. Each monitor tracks its own discoveries.
A future publication becomes eligible when its year arrives. Matching a shared
catalog record alone does not count as a personal copy.

## Windows Kobo patcher

The Windows app opens with a four-step wizard: BookFlow account login,
USB reader selection, confirmed pairing/patching, and safe eject/restart/sync.
Password login uses the normal BookFlow HTTPS login endpoint and keeps cookies
only in memory. External-login users can still paste a temporary pairing code.
The wizard creates its own code after confirmation, so password users do not
need to copy tokens or codes. See [Kobo setup and operations](kobo.md).

The wizard or Kobo settings screen creates a ten-minute, single-use `SM1` pairing code.
The code contains only the BookFlow origin, random pairing identity/nonce,
expiry and protocol version. The server validates its HMAC and stores only a
nonce hash. Claim attempts are rate-limited per code identity and source IP.
Public origins require HTTPS; loopback/private-LAN HTTP requires an explicit
warning in the patcher. A reserved endpoint remains inactive until the patcher
reads the saved configuration back and confirms the same endpoint. A failed
write leaves the previous pairing valid.

`BookFlowKoboPatcher-<version>-win-x64.exe` is built with Python 3.12,
Tkinter and PyInstaller `--onefile --windowed --noupx`. The release includes a
SHA-256 file and SPDX SBOM; tagged builds are Authenticode-signed when the
repository signing secrets are configured. The Windows release job rejects a
non-64-bit Python build and inspects the generated executable for the bundled
Python 3.12/Tk runtime before publishing it.

The patcher:

- detects Kobo volumes by the required `.kobo` structure without assuming a
  drive letter;
- requires an explicit selection when more than one Kobo is connected and
  shows volume, firmware/platform, model and a masked serial;
- never opens `KoboReader.sqlite`;
- configures the BookFlow library, registration, OAuth and reading service URLs in `[OneStoreServices]` while preserving encoding,
  BOM, comments, order and line endings;
- creates an immutable original backup and timestamped safety backups;
- can restore a selected full backup offline;
- can restore the official API endpoint and clear BookFlow service overrides without a backup;
- verifies every write and offers a user-triggered safe-eject action.

The download manifest exposes protocol, release, size and SHA-256. Cached
release assets are rechecked against their checksum and SPDX SBOM before every
download. If no compatible artifact exists, the Reader screen shows the
manual reader configuration instructions.

Production Kobo endpoints end at `/api/kobo/<token>`. The older `sync_url`
response is retained as a deprecated compatibility field.

## Web push

Configure:

| Variable | Purpose |
| --- | --- |
| `VAPID_PUBLIC_KEY` | URL-safe public VAPID key exposed to authenticated browsers |
| `VAPID_PRIVATE_KEY` | Private VAPID key or PEM used only by the server |
| `VAPID_SUBJECT` | `mailto:` or HTTPS VAPID contact |

Users may register multiple HTTPS (or loopback) browser endpoints, send a test
notification and filter
monitor, request, availability, request-process, metadata-report and backup events.
Delivery uses a separate durable job for each subscribed device and event.
Retries skip successful recipients. An incomplete VAPID configuration or zero
active subscriptions leaves the browser queue empty. Endpoints returning
HTTP 404 or 410 are retired.
Subscription key material is never returned by list routes or put in jobs/logs.

## Review files and imports

1. Place an EPUB in the `inbox` subdirectory of the configured books directory
   (normally `/books/inbox`). In Admin operations, open **Review import folder**
   and scan the folder. The scan lists up to 20 files per page. It skips nested
   folders and refuses symlinks, invalid containers and files over 100 MiB.
2. Check title, author, language, existing files and matching request count.
   A matching digest identifies an exact duplicate. Choose an existing catalog
   record and approve the import. Use manual upload on the intended book page
   when no matching title is found. The inbox is never automatically emptied.
3. BookFlow rechecks the digest of the staged copy and uses the normal
   catalog import path. A changed file requires a new review. A failed
   item does not affect its neighbors. The inbox needs no background watcher.

New EPUB imports record container, package, reading order and chapter
reference checks. These structural checks are not a full EPUBCheck report.
Review up to 50 files at once in **EPUB checks and reports**, search by title
or book ID, and recheck after a correction. Rechecking verifies the stored
digest and never rewrites an original. Package warnings alone do not trigger
automatic replacement.

A reader can report an opening issue, a Kobo-only problem or incorrect
metadata for a file in their own library. An administrator can inspect it
and resolve reports for the file. Only a confirmed wrong book or wrong
edition uses the shared replacement workflow. Other readers' copies remain
available during investigation.

The operations page also shows attempts unchanged for 24 hours, with the
client reference indicator, recipient count and existing import status.
Check the actual download client before retrying. Opening the page never
submits a download.

## Metadata governance

Users can report incorrect fields but cannot modify catalog metadata. Admins
review a queue, preview field-level diffs, apply changes with a source and
reason, compare the current snapshot with stored provider candidates (including
cover previews), inspect append-only revisions and field-provenance events, and
revert a prior revision.

## Backup and restore

The admin operations screen creates consistent SQLite backups plus configuration
files and a checksummed manifest. Ebook files, caches, logs and temporary files
are excluded. The default directory is `/config/backups`. In the Backup centre,
administrators can set the number of daily recovery points and older weekly
recovery points. The defaults are seven and four, respectively. Day and week
boundaries use UTC. Setting both values to zero keeps all backups.
BookFlow applies the policy to registered backups after the next successful
backup and preserves archives for staged restores. The storage overview
separates missing records from present files, shows free disk space, the
latest recorded successful verification and an uncompressed size estimate.
Keep a separate backup of your books. A missing archive record cannot
suppress a scheduled replacement.
BookFlow schedules a durable daily backup with jitter in addition to manual
creation. Backup failures can trigger a personal web-push rule.

Set `BACKUP_ENCRYPTION_KEY` to enable AES-GCM archive encryption. Restores are
verified and extracted into `/config/.restore-staging`. A restore is applied
only before database initialization on the next container start, after making a
complete `backups/restore-safety-*.zip` recovery archive of the current
database and configuration. If applying the staged restore fails, BookFlow
rolls both the database and changed configuration files back and retains the
staging directory, marker and safety archive for diagnosis or retry.

## PWA

BookFlow includes base-path-aware install metadata, 192/512/maskable icons,
an install/update prompt and an offline shell. Build-time generated hashes add
only the versioned JavaScript/CSS application shell to the precache. The service worker treats API,
authentication, download, pairing, Kobo and token traffic as network-only and
does not cache personal library data.

## Production acceptance checklist

The automated suite covers simulated FAT32, exFAT and NTFS-style volumes,
arbitrary drive letters, duplicate or malformed configuration sections,
read-only/write-failure paths, interrupted writes, rollback, both restore
flows, protocol replay/expiry, entitlement isolation and PWA cache policy.
Before publishing a production release, also record evidence for the checks
that require real external systems:

- patch, sync, restore and safe eject on at least one older and one current
  Kobo firmware version;
- the one-file EXE on a clean Windows x64 machine without Python installed,
  including antivirus reputation and Authenticode verification;
- VAPID delivery, retry and HTTP 410 retirement against a real push vendor;
- Hardcover and Open Library monitoring against configured production
  credentials and rate limits;
- an encrypted backup restore rehearsal in a disposable copy of the production
  configuration.
