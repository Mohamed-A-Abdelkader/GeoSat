
from pathlib import Path
import re

ROOT = Path(__file__).parent
APP = (ROOT / "app.py").read_text(encoding="utf-8")
UI = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")


def test_existing_dpapi_and_account_storage_preserved():
    assert "CryptProtectData" in APP and "CryptUnprotectData" in APP
    assert "def _save_provider_accounts" in APP
    assert "def _restore_saved_provider_credentials" in APP
    # Blank secret fields do not overwrite the encrypted secret already stored.
    assert "if token:entry['token']=token" in APP
    assert "_save_provider_accounts(saved_accounts)" in APP
    assert "if not token and secret.is_file(): token=_get_nasa_token()" in APP


def test_account_cards_are_already_consolidated():
    assert UI.count("NASA Earthdata") >= 1
    assert "One shared Earthdata token for ASTER, HLS and EMIT" in UI
    assert "USGS ERS username (shared)" in UI
    assert "USGS ERS password — LandsatLook" in UI
    assert "USGS M2M Application Token — Hyperion" in UI


def test_only_missing_failure_status_was_completed():
    assert "lastTestError" in APP
    assert "nasaLastTestError" in APP
    assert "Last connection test failed; token remains saved" in UI
    assert "Connection test failed; credentials remain saved" in UI


if __name__ == "__main__":
    test_existing_dpapi_and_account_storage_preserved()
    test_account_cards_are_already_consolidated()
    test_only_missing_failure_status_was_completed()
    print("PASS: account storage, DPAPI, credential restoration and consolidated cards retained; failure state completed")
