"""The wizard's pairing transaction, testable without the Windows interface."""

from __future__ import annotations

from .device import KoboDevice
from .pairing import PairingClient, PairingCode, PairingError
from .service import KoboPatcher, PatchError, PatchResult


def pair_and_patch(device: KoboDevice, code: PairingCode) -> PatchResult:
    patcher = KoboPatcher(device)
    patcher.current_endpoint()
    client = PairingClient(code)
    session: str | None = None
    written: PatchResult | None = None
    confirming = False
    try:
        session = client.claim()
        endpoint = client.complete(session, device.label or "Kobo")
        written = patcher.patch(endpoint)
        saved = patcher.current_endpoint()
        if saved != endpoint:
            raise PatchError("De teruggelezen koppeling komt niet overeen.")
        confirming = True
        client.confirm(session, saved)
        return written
    except (PairingError, PatchError, OSError):
        # A timeout may mean the server successfully committed. Roll back only
        # when confirmation was never attempted or cancellation is acknowledged.
        cancelled = client.revoke(session) if session else False
        if confirming and not cancelled:
            raise PatchError(
                "Het is onzeker of BookFlow de koppeling heeft bevestigd. Laat de Kobo aangesloten. "
                "Controleer je netwerk en koppel opnieuw met een nieuwe code."
            ) from None
        if written is not None:
            try:
                patcher.restore_backup(written.backup_path)
            except (PatchError, OSError):
                raise PatchError(
                    "Herstel van de vorige configuratie is mislukt. Houd de Kobo aangesloten en "
                    f"herstel deze reservekopie via Firmware-updates beheren of Kobo herstellen — {written.backup_path.name}."
                ) from None
            raise PatchError("Koppelen is mislukt. De vorige configuratie is teruggezet.") from None
        raise
