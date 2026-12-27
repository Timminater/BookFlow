"""Use real temporary Kobo configuration files and a simulated BookFlow server."""

import pytest

from kobo_patcher.device import KoboDevice
from kobo_patcher.pairing import PairingClient, PairingCode, PairingError
from kobo_patcher.service import KoboPatcher, PatchError
from kobo_patcher.workflow import pair_and_patch


@pytest.mark.parametrize("failure", ["readback", "confirm", "lost", "offline"])
def test_pairing_only_activates_verified_config(tmp_path, monkeypatch, failure):
    device = KoboDevice(tmp_path, "Kobo", None, None, None)
    device.config_path.parent.mkdir(parents=True)
    old = "https://books.example/api/kobo/old"
    new = "https://books.example/api/kobo/new"
    source = f"[OneStoreServices]\napi_endpoint={old}\n[Services]\n".encode()
    device.config_path.write_bytes(source)
    code = PairingCode("code", "https://books.example", "id", 4_000_000_000, 1)
    confirmations = 0
    active = old

    def exchange(_client, _method, path, data):
        nonlocal confirmations, active
        if path.endswith("/claim"):
            return {"session_id": "session"}
        if path.endswith("/reserve"):
            assert active == old
            assert device.config_path.read_bytes() == source
            return {"api_endpoint": new, "pending": True, "protocol_version": 1}
        if path.endswith("/confirm"):
            assert failure != "readback"
            assert data["api_endpoint"] == KoboPatcher(device).current_endpoint() == new
            confirmations += 1
            if failure == "confirm":
                raise PairingError("Rejected")
            active = new
            if failure == "offline" or confirmations == 1:
                raise PairingError("Reply lost")
            return {"confirmed": True}
        assert path.endswith("/session")
        return {"revoked": active != new}

    if failure == "readback":
        def verify(_self, _expected):
            raise PatchError("Read-back failed")

        monkeypatch.setattr(KoboPatcher, "_verify_written", verify)
    monkeypatch.setattr(PairingClient, "_request", exchange)
    monkeypatch.setattr("kobo_patcher.pairing.time.sleep", lambda _: None)
    if failure == "lost":
        assert pair_and_patch(device, code).endpoint == new
        assert confirmations == 2
    else:
        with pytest.raises(PatchError):
            pair_and_patch(device, code)
    assert KoboPatcher(device).current_endpoint() == active
    if failure in ("readback", "confirm"):
        assert device.config_path.read_bytes() == source
        assert active == old
    else:
        assert active == new
