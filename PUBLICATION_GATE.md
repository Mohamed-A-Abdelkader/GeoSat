# R7 pre-publication audit

Date: 2026-12-20. Private review only.

- R6 archive CRC and all 263 listed SHA-256 digests passed. All 59 original source-manifest entries matched.
- Citation YAML parsed successfully; formal CFF 1.2.0 schema validation remains pending (validator unavailable).
- Text screening for common GitHub/AWS token formats, private key headers, literal credential assignments and Windows user paths returned no matches under the patterns used. This is not a comprehensive secret audit; no Git history was supplied.
- All 25 table entries in Asset_register.csv exist; 18 figure entries refer to the separate publication package, not this source archive.
- No runtime files changed and no new runtime tests were run.

## Release gates

1. Confirm compilation provenance and redistribution rights for events.json and map_index.json. Public availability alone is insufficient.
2. Confirm rights for research masks and other fixtures, artwork and branding.
3. Validate CFF against official schema; add repository URL and DOI only when issued.
4. Verify interactive Windows source startup. Binary rebuilding requires missing launcher.go; binary redistribution is outside this source review.
5. Perform dedicated secret scan before public upload.
6. Obtain owner approval before public release; keep this archive private until gates are resolved.

## R8 update

## R8 | Windows interactive source check

On 2026-12-20 the author reported successful manual checks on Windows using the R7 source package: main interface, map display, AOI drawing, Sentinel-2 search, scene selection, preview, and Arabic/English switching. This is author-reported evidence, not an automated run or independently observed session. No new download or performance result is claimed.

Gate 4 is satisfied for the reported manual source startup scope only. Formal CFF validation remains pending: the official schema could not be retrieved in this environment. YAML parsing and basic field checks passed. Gates 1, 2, 5 and 6 remain open. No public release authorized or performed.
