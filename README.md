# GeoSat 1.0.14
GeoSat is a desktop application for finding satellite scenes, checking available assets and downloading selected data. A local Python service hosts the browser interface. The optical workflow can use post-acquisition validity masks to select additional scenes within an attempt budget. Separate screening and integrity checks support product inspection.

This source snapshot accompanies manuscript V17 Final. The application and interface files retain the original portable distribution layout under runtime/. Windows binaries and installed Python libraries are excluded. See RELEASE_REVIEW.md for limitations.

## Run from source on Windows
Use 64-bit Python 3.12 in a clean directory. In PowerShell, from the directory containing this README, run the following commands. Windows validation is documented in TESTING.md. Author-reported Windows interactive checks are documented in TESTING.md.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Set-Location runtime
..\.venv\Scripts\python.exe app.py --dev
```

Open the local URL printed in the terminal. Keep that terminal open and use Ctrl+C to stop the service. For startup problems inspect %LOCALAPPDATA%\GeoSat\startup-diagnostic.log privately. See Guide.html for the original user guide. Select a region and time range, choose a product, then review the scene and requested assets before downloading. Some providers require personal accounts. Never commit settings, provider credentials, signed URLs or local logs.

## Test from the repository root
Use Node.js for the JavaScript tests. Install the test dependencies in the virtual environment before running the Python suite.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
Set-Location runtime
Get-ChildItem test_*.js | ForEach-Object { node $_.FullName; if ($LASTEXITCODE) { throw $_.Name } }
..\.venv\Scripts\python.exe -X utf8 -m pytest -q -rs
Set-Location ..
.\.venv\Scripts\python.exe verify_evidence.py
```

## Research evidence
The tables directory contains 25 research CSV files. Asset_register.csv uses paths relative to the separate publication package, which includes the artwork. The reproducibility directory supplies the archived recovery inputs, selected scene IDs and masks. The verifier runs three offline checks with NumPy and Pillow and compares the two generated CSVs with archived results. It does not rerun scene selection. Full provider imagery and remaining operational experiments require separate access. See TESTING.md, checks.txt and pytest-results.txt for review runs.

For the Windows verification workflow see TESTING.md and run Check_Windows.cmd from an extracted copy. Browser testing is separate.

## License
Original GeoSat software is licensed under MIT (see LICENSE). Third-party components and research data are not relicensed by this notice. See RIGHTS_SCOPE.md. This repository is publicly available.

See THIRD_PARTY_NOTICES.md for the external index inventory, attribution and unresolved publication restrictions.

See PUBLICATION_GATE.md for the R7 audit and remaining release gates.

## Archived release and citation

GeoSat v1.0.14 is archived on Zenodo.

DOI: https://doi.org/10.5281/zenodo.25463638
