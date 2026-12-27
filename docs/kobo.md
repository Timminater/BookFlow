# Kobo setup and operations

## Windows wizard

Download the Windows patcher from **My settings → Kobo**. It includes Python
and Tk, so users do not need to install a runtime.

1. Enter the HTTPS address of your BookFlow instance and sign in with your own
   username/password. The app does not save passwords or login cookies to disk.
   Accounts that only use external login can instead create a temporary pairing
   code on the website and select the wizard's code option.
2. Connect the Kobo via USB, choose **Connect** on the reader, and select the
   intended reader. If several devices are attached, selection is mandatory.
3. Review the account, server and device. The wizard reserves an inactive token,
   backs up the configuration, writes the service URLs and firmware setting,
   updates cached resources and reads the file back. Only then does BookFlow
   exchange the previous token for the new one. Failed writes leave the previous
   token valid. The wizard retries confirmation safely if a reply is lost. If it
   cannot determine the outcome, leave the reader connected and repeat the wizard
   with a new code once connected to the network. Update both BookFlow and the
   patcher before replacing an existing pairing.
4. Safely eject, disconnect, restart the reader, connect to Wi-Fi and synchronize.
   Books must be present in that account's Kobo-sync list.

The official Kobo Store/OverDrive synchronization changes when using BookFlow.
Existing files and `KoboReader.sqlite` are not edited by the patcher. The
offline restore option can restore a saved configuration or the official Kobo
endpoint without an account login.

### Pairing API and recovery

The website issues a single-use code at `POST /api/v1/users/me/kobo-pairing-code`.
The wizard uses the following routes under `/api/kobo/pair` on the confirmed
server. Treat both the session and the full endpoint as secrets.

| Request | Result |
| --- | --- |
| `POST /claim` with `code` | Returns a short-lived `pairing_session` and the original server address. |
| `POST /reserve` with `pairing_session` and `device_label` | Returns the inactive `api_endpoint` once. The existing token stays valid. |
| `POST /confirm` with `pairing_session` and the saved `api_endpoint` | Verifies the endpoint, checks that the previous pairing is unchanged, and switches credentials atomically. Repeating the same confirmation within the session succeeds while this pairing remains active. |
| `DELETE /session` with `pairing_session` | Cancels a pending reservation. A confirmed two-step pairing can only be revoked from BookFlow's account controls. |

If USB writing or verification fails, the wizard attempts to restore the
previous configuration. A confirmed cancellation after a failed server
confirmation also restores that backup. When the result is uncertain the
wizard leaves the saved file in place, because the server may have switched
tokens already. An expired reservation cannot be activated. The legacy
`POST /complete` route remains available only for initial pairing with no
active token. Previously configured readers can continue to sync unchanged.

## Upgrading an existing reader or configuring it manually

After updating the server, run the matching patcher once on each reader that
needs BookFlow-only sync. You can also keep an existing personal URL and set
the following values in `.kobo/Kobo/Kobo eReader.conf` under the existing
`[OneStoreServices]` section. Back up the file first. Replace `BASE` in each
line with the full personal HTTPS URL ending in `/api/kobo/<token>`.

```ini
api_endpoint=BASE
authorize_endpoint=BASE/authority
oauth_host=BASE/oauth
reading_services_host=BASE
notebooks=BASE/api/internal/notebooks
```

Safely eject, disconnect, restart the reader and choose **Sync now**. Reader
settings in BookFlow can generate and copy all five lines together. Generating
a new URL invalidates the previous pairing. Restore the configuration backup
to return to the exact previous service settings.

BookFlow issues its own device identity and short-lived access tokens. The
personal URL authenticates registration, renewal and library requests. Signing
out ends the device session. Revoking the pairing in BookFlow also disables
re-registration with that URL.

## Firmware updates

Deploy the matching server first. Check that `GET /api/kobo/firmware/check`
on the reader's HTTPS host returns HTTP 200 and JSON with `UpgradeType` set
to `0` and no download URL. This public route returns a fixed response,
including for preview requests. It uses no library token or serial number
in the URL and makes no upstream request.

The Windows patcher directs standard firmware checks to this route when
pairing a reader. A server update or a library sync alone cannot change
the separate device setting on an already paired reader.

1. Connect the reader over USB and choose **Connect**.
2. In the updated patcher choose **Firmware-updates beheren of Kobo herstellen**,
   select the device, then choose **Firmware-updates blokkeren**.
   This works offline and preserves the existing pairing and library.
3. Eject safely, disconnect and restart. At the next firmware check, verify
   that the proxy sees a successful request to `/api/kobo/firmware/check`.
   Check **Sync now** separately. A successful book sync alone does not
   confirm that the reader used the firmware route.

For manual setup, back up the config and add or replace the following key
under **[Services]**. Use the public BookFlow origin and keep the existing
`[OneStoreServices]` section intact. Reader settings shows a copyable line.

```ini
[Services]
UpgradeServiceUrl=https://books.example.org/api/kobo/firmware/check
```

This affects automatic and manual checks that use this setting, including
security updates. Use **Blokkade van firmware-updates opheffen** to resume
normal checks while retaining BookFlow. Restoring official sync also removes
the BookFlow override. Restore a backup to recover a custom URL exactly.

This cannot cancel downloaded packages, disable USB installations or control
alternate services such as the sideloaded-mode fallback. It does not change
beta enrollment. Confirm behavior on the target firmware before a wider rollout.

## Docker and Unraid

Both release images include the tested patcher, checksum and SPDX metadata at
`/opt/bookflow/kobo-patcher`. On application startup, BookFlow copies missing
version-matched assets into **`/config/kobopatcher`**. Existing replacements are
preserved. Downloads are served from this persistent directory, with checksum
and protocol/version verification for every request. The volume works without
GitHub access. A matching GitHub release is a fallback for unbundled builds.

With `/mnt/user/Docker/bookflow/config` mounted at `/config`, the host directory is:

```
/mnt/user/Docker/bookflow/config/kobopatcher
```

To replace the current patcher without rebuilding the container, upload the
complete set for the running BookFlow release:

```
BookFlowKoboPatcher-1.2.9-win-x64.exe
BookFlowKoboPatcher-1.2.9-win-x64.exe.sha256
BookFlowKoboPatcher-1.2.9-win-x64.exe.spdx.json
```

Keep the version and protocol metadata consistent and update the checksum when
rebuilding the EXE. Stage replacement files outside the download directory and
replace the sidecars and EXE together; an incomplete set is not served. Refresh
the Kobo settings page afterwards. No container restart is needed. New releases
seed their own version, preserving old files for operator-managed rollback.

The release pipeline builds/tests the Windows app first and then bundles those
same artifacts into both Docker images. It uploads the EXE and sidecars to a
draft GitHub release; publish that release after all image jobs pass.

## Device protocol and validation

The token endpoint is a Kobo Store API base URL, not an OPDS feed. Initialization
returns `Resources`; auth/refresh requests use the reader's JSON contract; sync
returns entitlement arrays and a signed `X-Kobo-Synctoken`. Completed syncs retain
their checkpoint across server restarts and later library changes. Metadata,
download links, covers, removal and reading-state requests check the token owner.
Only EPUB/KEPUB files are advertised to this device API. The synthetic internal
change journal is never sent directly to the reader.

Protocol field names were checked against the independent
[Calibre-Web implementation](https://github.com/janeczku/calibre-web/blob/master/cps/kobo.py).
Automated tests exercise initialization, auth, paginated/delta sync, download,
bookmarks, cross-user isolation, the production browser-origin guard and patcher
login/rollback. These are distinct from physical firmware acceptance.

### Device compatibility

Compared against [Calibre-Web](https://github.com/janeczku/calibre-web/blob/master/cps/kobo.py)
and [Grimmory's Kobo services](https://github.com/grimmory-tools/grimmory/tree/develop/backend/src/main/java/org/booklore/service/kobo).
These independently implement the unofficial device API; matching their wire
shapes does not replace testing on physical firmware.

| Area | BookFlow behavior |
| --- | --- |
| Bootstrap | Explicit OneStore flags, library-book resource and authenticated affiliate/assets/deals/subscription compatibility routes. |
| Authentication | Personal revocable token, device authentication and refresh, local OAuth host and OIDC discovery/token bootstrap; no forwarding of credentials to Kobo. |
| Library | Stable book IDs, signed paginated delta cursor, metadata/downloads, covers and deletion tombstones. |
| Reading progress | Newest reading timestamp wins in both directions, including intentional backwards moves; stale offline writes cannot replace newer reading. |
| Web resume | Server timestamps are compared with local saved positions; Kobo updates clear obsolete web CFIs or replace them with translated CFIs. |
| Sentence positions | The pinned kepubify converter exports a separate cached KEPUB. Original EPUB CFIs map to real KoboSpan IDs and back, only when chapter text matches. Unsupported locators/editions retain percentage-only progress. |
| Collections | Enabled personal shelves publish one-way Kobo collections. BookFlow sends changes and removals through the same sync cursor as books. A manual selection survives removal of a shelf. |
| Store services | Purchases, subscriptions and loyalty functionality are not implemented; optional device requests receive the explicit compatibility shapes. The wishlist answers with an empty page. |
| Discover | The reader's Discover tab shows BookFlow rows instead of the Kobo Store (see below). |

### Delivery status

Open **Kobo Sync** and select a book. If no reader is paired, use **Pair your
Kobo**. Once paired, `GET /api/v1/users/me/kobo-delivery` returns the device
label and one status per book for the signed-in user and current pairing.

| Status | Meaning |
| --- | --- |
| `selected` | Waiting for the next library sync. |
| `offered` | BookFlow included the selected edition in a sync response. |
| `requested` | The Kobo requested the file and BookFlow returned HTTP 200 or 206. This does not prove that the reader saved or opened the file. |
| `skipped` | The format is unsupported, the file is unavailable, or EPUB preparation failed. Other books continue to sync. |

After correcting a problem, use **Offer again** and synchronize on the reader.
This sends `POST /api/v1/users/me/kobo-books/{bookId}/retry` and creates a fresh
revision for the current edition without changing the source of the selection.
The server returns 202 on success, 404 for an unavailable selection and 429 for
a second attempt within a minute. Pairing another reader resets delivery
indicators. A later reading action cannot hide a replacement edition.

### Smart shelves and Kobo collections

1. Enable Kobo sync in settings. In **My library**, choose filters and select
   **Save filters as shelf**. Enter a name and enable **Also sync as a Kobo
   collection**.
2. Select **Preview**. Check membership and additions or removals, then select
   **Save**. Sync the reader to receive the collection.
3. Use the menu beside the shelf to rename it, apply new filters, disable Kobo
   sync for that shelf or remove the shelf. Deleting a shelf leaves the books
   in the personal library. The reader keeps each book as long as it is selected
   manually or by another enabled shelf.

Membership follows the filters on future syncs. Only accessible EPUB and KEPUB
files qualify. BookFlow manages the collections in one direction. Edits made on
the reader do not change the saved filters. The web client lists personal
shelves via `GET /api/v1/library/shelves`. A `POST` to that route previews the
change. Resubmitting with the returned preview as `confirm` saves it only if
the preview still matches. The device receives `NewTag`, `ChangedTag` and
`DeletedTag` entries through `/v1/library/sync`. A rename preserves the tag ID.
The device can also fetch its current tags at `/v1/library/tags`.

### Discover tab

Nickel builds Discover from `featured_lists` (the rows) and `featured_list`
(one row's books). BookFlow answers both from its own data, scoped to the
token's user, and never contacts Kobo:

| Row | Content |
| --- | --- |
| Nog niet op je Kobo | Library books with a readable file that are not on this user's Kobo sync list. |
| Nieuw in BookFlow | The catalog's most recently imported books, as on the web home page. |
| Bestseller 60, Fictie, Non-fictie, Spanning, Jeugd, Culinair | The active Bestseller 60 snapshot. |

Empty rows are left out. Books use the store's `{"Book": {...}}` item shape with
`IsFree: true`, the BookFlow cover template and a description re-encoded as
plain paragraphs. Covers for books that are not on the reader are served only
when the book has an imported file or belongs to the active Bestseller 60
snapshot. The paging envelope (`Items`, `TotalItemCount`, `TotalPageCount`,
`CurrentPageIndex`, `ItemsPerPage`, `VersionCode: 2`) was copied from responses
observed from `storeapi.kobo.com` in November 2026; that API is undocumented, so
physical firmware testing remains the acceptance check.

Other store pages the reader opens from Discover:

| Request | BookFlow answer |
| --- | --- |
| `featuredforkoboplus` (Kobo Plus tab) | The same BookFlow rows. |
| `featured/{id}` for a remembered Kobo Store list, such as "Top 50 Books" | The first Bestseller 60 row, or "Nieuw in BookFlow". |
| `products/books/{id}` (product page) | The book, when it has an imported file or is in Bestseller 60. |
| `products/{id}/recommendations` | Other catalog books by the same author. |
| `products?q=` (store search) | The catalog search used by the website. |
| `POST library/{id}` (the free "get" button) | A book with an EPUB goes to the library and the Kobo sync list; the next sync downloads it. A book without a file (most Bestseller 60 titles) becomes a request with the default release profile and "add to Kobo when available", following the same approval rules as the website. Without an active release profile it answers 409. |
| `products/{id}/reviews`, `nextread`, `dailydeal`, `user/recommendations`, `user/wishlist` | Empty answers in the store's shape. |

Categories and per-product prices still answer 404; their shapes need a Kobo
account to observe.

KEPUB metadata size and downloaded bytes come from the same derived file. The
original library EPUB and its file ID remain unchanged. Readers which already
downloaded the old EPUB may need to remove its local download and download the
book again to obtain sentence markers; do not delete their library entitlement.

BookFlow recognizes named HTML characters such as `&nbsp;` in older XHTML
chapters without modifying either file or fetching an external DTD. A malformed
chapter no longer prevents position mapping in other chapters. The web reader
keeps the page that contains the saved Kobo sentence, even if the page starts
at a slightly different percentage.

For older progress records with only a percentage, the web reader can recover
the sentence if BookFlow still has the matching Kobo bookmark and a single
eligible EPUB and KEPUB pair from that time. This lookup leaves saved progress
unchanged. If the edition or bookmark cannot be verified, the reader uses the
percentage.

Temporary converter output must end in `.kepub.epub`: kepubify treats a plain
`.tmp.epub` output as a copy operation. The conversion cache contract is versioned
to bypass older unchanged-EPUB results without deleting the original files.

Physical acceptance is pending for Marion's Kobo (reported firmware
4.38.23828). Test web-to-reader and reader-to-web after closing the book and
synchronizing, including a backwards move. Record the observed result;
automated tests alone are not proof of successful physical reader sync.

The first September 27 device retest still stopped after initialization despite
HTTP 200. The missing `oauth_host` bootstrap was then added based on
[Calibre-Web-Automated #1418](https://github.com/crocodilestick/Calibre-Web-Automated/issues/1418)
and [BookOrbit #766](https://github.com/bookorbit/bookorbit/issues/766).
Discovery returns endpoint configuration, not a token response; all identity
compatibility endpoints remain protected by the personal URL token.
