
import ast, json, platform, re, sys, tempfile, threading, os
from datetime import datetime
from pathlib import Path

APP_PATH = Path(__file__).with_name("app.py")
TREE = ast.parse(APP_PATH.read_text(encoding="utf-8"))
FUNCS = {n.name: n for n in TREE.body if isinstance(n, ast.FunctionDef)}
ns = {"re": re, "os": os}
exec(compile(ast.Module(body=[FUNCS["_diagnostic_redact"]], type_ignores=[]), str(APP_PATH), "exec"), ns)
redact = ns["_diagnostic_redact"]


def test_redaction():
    payload = {
        "accessToken": "secret-token-value",
        "downloadUrl": "https://signed.example/file?X-Amz-Signature=secret",
        "authorization": "Bearer secret-bearer",
        "error": "password=secret-password",
        "safe": "USGS returned 198 band options",
    }
    clean = redact(payload)
    text = json.dumps(clean)
    for secret in ("secret-token-value", "secret-bearer", "secret-password", "X-Amz-Signature"):
        assert secret not in text
    assert "198 band options" in text


def test_report_file_is_small_and_sanitized():
    import os, shutil
    with tempfile.TemporaryDirectory() as tmp:
        from safety113 import atomic_bytes
        local = dict(ns,atomic_bytes=atomic_bytes)
        local.update({
            "json": json, "platform": platform, "sys": sys, "Path": Path,
            "home": Path(tmp),
            "last_hyperion_search_diagnostics": {
                "dataset": "eo1_hyp_cloud_band_files_combined",
                "apiToken": "never-include-this",
                "pageCount": 4,
                "note": "authorization: Bearer hidden-value",
            },
            "hyperion_rows": [{
                "id": "EO1H0250282017031110K2", "date": "2017-03-11",
                "dataset": "eo1_hyp_cloud_band_files_combined",
                "options": [{"id": "L1GST", "productName": "Hyperion L1GST",
                             "catalogBandCount": 50, "availableBandCount": 25,
                             "calibratedAvailableBandCount": 18,
                             "expectedCalibratedBandCount": 198,
                             "missingCalibratedAvailableBands": list(range(26, 58)),
                             "fileGroups": ["hyp_l1gst_all"], "optionIds": ["opt-1"], "downloadSystem":"EE", "secondaryDownloadCount":2, "sourceDatasets":["eo1_hyp_cloud_band_files_combined"]}],
            }],
            "hyperion_search_lock": threading.Lock(),
            "hyperion_search_state": {"status":"complete","stage":"complete","fingerprint":"safe","searchParams":{"start":"2001-05-01","end":"2017-03-13","limit":50}},
            "hyperion_download_lock": threading.Lock(),
            "hyperion_download_state": {
                "status": "partial", "completed_files": 1, "total_files": 25,
                "expectedCalibratedBandCount": 198, "downloadedCalibratedBandCount": 18,
                "missingCalibratedBandNumbers": list(range(26, 58)),
                "downloadRequestSummary": {"requestedDownloadCount": 25, "failedDownloadCount": 24},
                "files": [{"entityId": "EO1H..._B001_L1GST_TIF", "filename": "B001_L1GST.TIF",
                           "size": 79274, "sha256": "abc", "status": "downloaded_and_verified",
                           "bandNumber": 1, "band_file_count": 1}],
                "failedDownloads": [{"errorMessage": "password=should-not-appear"}],
            },
        })
        exec(compile(ast.Module(body=[FUNCS["_hyperion_diagnostic_report"]], type_ignores=[]),
                     str(APP_PATH), "exec"), local)
        report = local["_hyperion_diagnostic_report"]()
        assert report["saved"] is True
        assert report["filename"].startswith("GeoSat_Diagnostic_Report_")
        assert "never-include-this" not in report["content"]
        assert "hidden-value" not in report["content"]
        assert "should-not-appear" not in report["content"]
        assert "198" in report["content"]
        assert "searchState" in report and "fingerprint" in report["content"]
        assert "searchParams" in report["content"] and "secondaryDownloadCount" in report["content"]
        assert "sourceDatasets" in report["content"]
        saved = Path(tmp) / "Diagnostics" / report["filename"]
        assert saved.is_file() and saved.stat().st_size < 100_000


if __name__ == "__main__":
    test_redaction()
    test_report_file_is_small_and_sanitized()
    print("PASS: diagnostic report is compact, useful and redacts credentials/tokens/signed URLs")
