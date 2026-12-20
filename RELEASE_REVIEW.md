# Private review before public release
The frozen portable ZIP SHA-256 is b96f86deeec094ae034c0e0e001dd99998189263014652c41807ff1861b21133. Source provenance is recorded in source-manifest.csv. Source paths remain relative to GeoSat. The original Windows CMD launcher depends on an embedded pythonw.exe and is retained for regression checks only. The historical runtime/build.py requests launcher.go, which is absent from the archive. Do not use that script as a working EXE build recipe. Recover the matching launcher source for binary rebuilding.

## Release decisions
- The owner approved MIT for original GeoSat code and supplied the copyright name Mohamed A. Abdelkader. Confirm remaining rights to branding, tests and data. Preserve the Leaflet BSD 2-Clause notice. Review the provenance and redistribution terms of ui/events.json and ui/map_index.json and research fixtures. The Python runtime license does not cover GeoSat.
- portable-versions.txt records 16 observed distributions. The direct dependency list is derived from the bundle. Third-party shapefile.py and click_plugins.py are excluded in favor of installed packages. Confirm clean Windows installation, full tests, provider access and startup. Review third-party notices before any binary redistribution.
- A text pattern screen for common token assignments, private key headers, credential formats and Windows user paths flagged two lines in the diagnostic redaction test. Review the fixtures and run a dedicated secret scan before publication. No Git history was supplied. This screen cannot certify absence of secrets.
- CITATION.cff contains the supplied author name and MIT identifier. YAML parsing passed; formal CFF schema validation remains pending. Add the approved repository, release date and DOI when issued. No public repository or DOI has been created.
- Review remaining operational data permissions, replace private source references with accessible identifiers, and archive missing scripts and fixtures. The included checks cover a subset of manuscript results.
- checks.txt records local Linux test execution only. See TESTING.md for isolated Python results. The adapted Chromium fixture passed on Linux. Windows self-test and targeted rerun passed. Interactive Windows startup remains unverified. The archived historical test generator is included for provenance.

## Data provenance follow-up
- runtime/ui/events.json has 55 records. core.py reads the index for Maxar discovery. Confirm the source and terms for redistribution of this index separately from imagery access.
- runtime/ui/map_index.json contains 4,339 features. ui/app.js loads it for Army map references. Confirm compilation and redistribution terms for this geographic index. URLs alone do not establish permission.
- Keep these files in private testing to preserve behaviour. Record the owner's rights decision before public distribution. Installed distribution metadata in dependency-notices.md covers package labels only.

## R6 documentation review
See THIRD_PARTY_NOTICES.md for the official provider terms and actual index inventory. Compilation provenance remains unresolved; public release is not authorized by this review.

## Pre-publication update - 2026-12-20

- GeoSat 1.0.14 is hosted in a public GitHub repository.
- Repository: https://github.com/Mohamed-A-Abdelkader/GeoSat
- V17 Final is the designated reference manuscript.
- All 264 SHA-256 entries passed before documentation updates.
- Gitleaks 8.30.1 directory and Git history scans detected no secrets within the scan scope.
- CFF 1.2.0 schema validation passed using cffconvert 2.0.0.
- Citation metadata include ORCID and repository URL.
- Gate 4 is satisfied within the author-reported R8 verification scope.
- Gate 1 documentation is managed by the owner.
- Gate 2 rights confirmation and Gate 6 public release approval were provided by the author on 2026-12-20.
- No new runtime tests or scientific experiments are claimed.
- Existing technical and licensing limitations remain applicable.
- No public release or DOI has been issued.
