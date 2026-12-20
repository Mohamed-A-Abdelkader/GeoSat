# Third-party notices and data provenance

Review date: 2026-12-20. MIT applies only to original GeoSat code owned by Mohamed A. Abdelkader.

## Maxar Open Data
`runtime/ui/events.json` contains 55 event records with collection URLs, bounding boxes and acquisition collection URLs. It contains no embedded imagery. The AWS registry identifies the imagery and metadata dataset as CC BY-NC 4.0. Credit: Maxar Open Data Program. Source: https://registry.opendata.aws/maxar-open-data/ (accessed 2026-12-20). License: https://creativecommons.org/licenses/by-nc/4.0/. The index is not licensed under GeoSat's MIT license. The origin and rights of this particular compilation remain unconfirmed; retain privately until resolved. Commercial use of provider data is not authorized by GeoSat's license.

## Army Maps references
`runtime/ui/map_index.json` contains 4,339 point features with name, title and URL properties, including 4,214 distinct URLs. All URLs use www.lib.utexas.edu. No map images are embedded. Courtesy of the University of Texas Libraries, The University of Texas at Austin. The library permits direct linking and describes most scanned maps as public domain, with exceptions. Sources: https://maps.lib.utexas.edu/maps/faq.html and https://lib.utexas.edu/material-usage-statement?maps=yes (accessed 2026-12-20). This does not establish rights to the particular index compilation or accuracy of coordinates. The legacy collection is archived; link availability was not tested. Retain the index privately until provenance is confirmed.

## Software and online services
Leaflet retains its bundled BSD notice (runtime/ui/Leaflet-LICENSE). Installed dependencies retain their own licenses; see dependency-notices.md. Online imagery, basemaps and provider services remain subject to their own terms. This review does not authorize redistribution of the portable executable, native libraries or research imagery.

## Release status
R6 is a private review snapshot. No index or application source was modified. No new runtime tests were performed. Public release remains on hold pending compilation provenance, research fixture rights, secret review and citation schema validation.
