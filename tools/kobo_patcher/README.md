# BookFlow Kobo Patcher

This is a Windows x64 Tkinter application packaged as one `BookFlowKoboPatcher.exe`.
It has no runtime dependency outside Windows and Python's standard library (PyInstaller is used only for packaging).

The patcher only identifies a mounted volume as a Kobo when all of these existing files are present:

- `.kobo\Kobo\Kobo eReader.conf`
- `.kobo\KoboReader.sqlite`
- `.kobo\version`

It configures `api_endpoint`, `authorize_endpoint`, `oauth_host`, `reading_services_host` and `notebooks` under `[OneStoreServices]`. It rejects ambiguous sections and service lines. Before a patch, the original is preserved once as `Kobo eReader.conf.bookflow-original.backup`, and every mutating action creates another timestamped backup. Writes are staged and verified on the same volume before replacing the configuration.

New pairings also set `[Services]` → `UpgradeServiceUrl` to the server's public
`/api/kobo/firmware/check` route. Deploy the matching server first. Existing
readers can enable or remove this override offline under **Firmware-updates
beheren of Kobo herstellen** without rotating tokens. This affects manual
and security updates using the same service. See [limits and verification](../../docs/kobo.md#firmware-updates).

`Restore from BookFlow backup` works offline. `Restore official Kobo sync` also works without a backup. It resets the API endpoint to `https://storeapi.kobo.com` and clears BookFlow service overrides so the firmware can use its defaults again.

If a write and its automatic rollback both fail, leave the Kobo connected. The
patcher reports that condition explicitly; use a BookFlow backup restore
before ejecting the device.

## Build on Windows

Use Python 3.12 on Windows x64:

```powershell
cd tools\kobo_patcher
.\build.ps1
```

The command refuses a non-64-bit interpreter and places the EXE, a SHA-256 file
and an SPDX SBOM in `dist`. The tagged GitHub workflow checks that the archive
contains Python 3.12 and Tkinter, verifies the checksum/SBOM and, when signing
secrets are configured, verifies the Authenticode signature before publishing.
An unsigned local build is suitable for development only.

The EXE starts a Dutch four-step wizard: sign in with a BookFlow account,
connect/select the Kobo, confirm the pairing and patch, then safely eject and
synchronize. HTTPS login cookies stay in memory and passwords are not saved.
An `SM1.<payload>.<signature>` code remains available for external-login users.
The app creates the code in the background for password logins. The server
validates the signature and expiry during claim and reservation. The wizard
reserves an inactive endpoint before writing. It confirms the installation
only after reading that endpoint back from the Kobo. This exchange requires
the updated server. A lost confirmation can be retried within the pairing
session. If the result remains uncertain, leave the USB cable attached and
repeat the wizard with a fresh code once BookFlow is reachable again.

Both release Docker images include the EXE and copy it to `/config/kobopatcher`
for downloads. See [Kobo operations](../../docs/kobo.md) for volume replacement.
