# GeoSat 1.0.14 source verification
Run from the extracted repository root on Linux with Python 3.12 and Node.js installed.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python -m pip check
.venv/bin/python verify_evidence.py
cd runtime
../.venv/bin/python app.py --self-test
../.venv/bin/python smoke_http_112.py
../.venv/bin/python -m pytest -vv -rs -p no:cacheprovider
for script in test_*.js; do node "$script" || exit 1; done
```

The Windows equivalent uses the executable in .venv\Scripts. Use a fresh local user profile for independent tests. The self-test writes a status file under the local GeoSat profile. The HTTP test launches a local service and uses a simulated provider. It exercises search and retrieval of an archive containing 198 TIFF bands. No live provider transfer is implied.

## Observations
The initial Python run using a shared system environment passed 125 tests with one skip. A fresh Linux environment with all 16 portable package versions plus pytest and Pillow exposed a missing test dependency. The first isolated run had 124 passes, one failure and one skip. The NetCDF fixture in test_stability_113.py imports scipy.io.netcdf_file. SciPy is now included for testing. Application files remain unchanged. The version list records the environment used for the corrected run.

The skipped test requires GEOSAT_HYPERION_SAMPLE_DIR to point to a folder with exactly five matching EO1H1790412017011110P0_B* files. Use the original external fixture if available. Do not substitute files from another acquisition. Warning categories include pending deprecation of affine multiplication syntax and missing georeferencing in a test dataset. Review these before future package upgrades.

The scientific evidence checks reproduce the two archived summary CSVs and verify the real-scene mask union. The numerical rerun and software regression run have separate scopes. The V16 manuscript still describes its original evaluation environment.

Corrected isolated run on Linux x86_64, Python 3.12.16 and Node.js 24.24.0. Python reported 125 passes, 1 skip, 79 warnings and 0 failures. Dependency consistency, application self-test and local HTTP integration passed. The eight JavaScript scripts also passed. No Windows executable was built.

## Windows check
Extract to a writable folder. Install Python 3.12 x64 with the py launcher. Node.js is optional for the eight JavaScript scripts. Double-click Check_Windows.cmd. It creates a local virtual environment and downloads dependencies using pip. It runs checks with a temporary application profile. Only share validation-summary.txt after reviewing it. If installation fails before the runner starts, no fresh report is produced. The wrapper requires Windows. Its Python runner was exercised on Linux.

## Browser interaction
From the root with Node.js and a compatible Chromium browser installed, run the following in a disposable copy.
```sh
npm install --no-save --package-lock=false playwright@1.62.1
GEOSAT_CHROME_PATH=/path/to/chromium node validation/browser_check.js runtime/ui
```
Use only local trusted fixtures. The harness launches headless Chromium without its sandbox and intercepts external page requests. On Linux with Chromium 158.0.8127.0 and Playwright 1.62.1 the archived smoke_browser_114.js stopped at line 33 when returning the Leaflet object exceeded the serialization depth. The separate validation copy discards unused map.setView and map.fire return values with void. Assertions and application code are unchanged. The adapted test passed using a simulated catalogue of 631 footprints. It covers click handling, pagination, overlapping polygons, selection colours, focus, pan and zoom, Arabic redraw and EMIT layer isolation. Live provider service and Windows browser behaviour remain unverified.

## R4 packaging update | Windows 11, Python 3.12.10
The two Windows records in validation/ document the original R3 run and its targeted rerun on the same reported platform. The original HTTP assertions completed before a Windows sharing violation during temporary directory cleanup. The activity-state test failed when reading UTF-8 source using CP1252. The rerun enables Python UTF-8 mode and transfers temporary profile cleanup to the parent process after the HTTP subprocess exits. The wrapper changes only the test context in memory. Original HTTP assertions, application code and test source files are preserved.

The uploaded rerun recorded HTTP exit 0, successful cleanup for both profiles, 125 Python passes, 1 skip, 79 warnings and no failures. The skip at test_hyperion_112.py:160 requires five external TIFFs. The summary does not identify individual Windows warnings. The eight JavaScript tests, dependency checks, self-test and evidence checks passed in the initial Windows run. These are two runs. The Windows evidence covers mocked HTTP and excludes live downloads and interactive browser checks.

Check_Windows.cmd now invokes this same rerun through validation/check_source.py. Review both validation-summary.txt and retest-R3.txt. The Windows records predate this packaging change. The integrated R4 runner was checked on Linux. R4 changes the repository package only. GeoSat remains version 1.0.14.

## R8 | Windows interactive source check

On 2026-12-20 the author reported successful manual checks on Windows using the R7 source package: main interface, map display, AOI drawing, Sentinel-2 search, scene selection, preview, and Arabic/English switching. This is author-reported evidence, not an automated run or independently observed session. No new download or performance result is claimed.
