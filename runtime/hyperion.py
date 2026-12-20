"""USGS M2M adapter for EO-1 Hyperion search and real product downloads.

The adapter deliberately discovers dataset aliases and download product IDs at
runtime; it never assumes that a scene has a particular processing level or
product option.  Credentials/API session management are injected by app.py.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import zipfile
import shutil
import tarfile
import stat
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import PurePosixPath
from pathlib import Path
from urllib.parse import urlparse, unquote, urljoin
from safety113 import atomic_json, load_json, require_space, strong_etag, file_hash

import requests
from shapely.geometry import Polygon, shape, mapping, box
from shapely.ops import unary_union

MISSION_START = "2001-05-01"
MISSION_END = "2017-03-13"
# These are the actual EO-1 Hyperion collections returned by the USGS M2M
# inventory. ALI collections must never be accepted as Hyperion candidates.
KNOWN_ALIASES = (
    "eo1_hyp_pub", "eo1_hyp_cloud_band_files_combined",
    "EO1-HYPERION", "eo1_hyperion", "eo1-hyperion", "EO1_HYPERION",
    "eo1hyperion", "eo1_hyperion_l1", "eo1_hyperion_l1r",
)
DOWNLOAD_TIMEOUT = (30, 180)
CALIBRATED_BANDS = frozenset(range(8, 58)) | frozenset(range(77, 225))


def _flatten_strings(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield str(k)
            yield from _flatten_strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _flatten_strings(v)
    elif isinstance(value, (str, int, float)):
        yield str(value)


def _dataset_alias(item):
    if not isinstance(item, dict):
        return ""
    return str(item.get("datasetAlias") or item.get("datasetName") or item.get("alias") or "").strip()


def _is_ali_alias(alias):
    compact = _level_key(alias)
    return compact.startswith("eo1ali") or "advancedlandimager" in compact or re.search(r"(^|_)ali($|_)", str(alias or "").casefold()) is not None


def _is_hyperion_dataset(item):
    if not isinstance(item, dict):
        return False
    alias = _dataset_alias(item)
    if _is_ali_alias(alias):
        return False
    compact = _level_key(alias)
    if "hyperion" in compact or "eo1hyp" in compact or compact.startswith("hyp"):
        return True
    # Only trust descriptive fields when the alias itself does not identify ALI.
    descriptive = " ".join(str(item.get(k) or "") for k in (
        "datasetName", "collectionName", "description", "sensor", "instrument"
    )).casefold()
    return "hyperion" in descriptive and "advanced land imager" not in descriptive


def _dataset_priority(item):
    alias = _dataset_alias(item).casefold().replace("-", "_")
    if alias == "eo1_hyp_pub":
        return (0, alias)
    if alias == "eo1_hyp_cloud_band_files_combined":
        return (1, alias)
    if "hyperion" in alias or "hyp" in alias:
        return (2, alias)
    return (3, alias)


def _is_hyperion_scene(scene, dataset_alias=""):
    if not isinstance(scene, dict):
        return False
    identifiers = [
        scene.get("entityId"), scene.get("displayId"), scene.get("sceneId"),
        scene.get("productId"), scene.get("identifier"),
    ]
    compact_ids = [re.sub(r"[^A-Z0-9]", "", str(v or "").upper()) for v in identifiers if v]
    # EO1A is the ALI instrument. It is always rejected, even if a catalog
    # description or a mixed archive field happens to contain "Hyperion".
    if any(v.startswith("EO1A") for v in compact_ids):
        return False
    if any(v.startswith("EO1H") for v in compact_ids):
        return True
    hay = " ".join(_flatten_strings(scene)).casefold()
    if "advanced land imager" in hay or re.search(r"\bali\b", hay):
        return False
    alias = str(dataset_alias or "").casefold()
    return "hyp" in _level_key(alias) or "hyperion" in hay


def discover_hyperion_datasets(request_fn):
    """Return only real Hyperion dataset aliases; never accept EO-1 ALI."""
    datasets = request_fn("dataset-search", {}) or []
    if isinstance(datasets, dict):
        datasets = datasets.get("results") or datasets.get("datasets") or datasets.get("data") or []
    if not isinstance(datasets, list):
        datasets = []
    matches = []
    seen = set()
    for item in datasets:
        alias = _dataset_alias(item)
        if alias and _is_hyperion_dataset(item):
            key = alias.casefold()
            if key not in seen:
                matches.append(item)
                seen.add(key)
    # Some M2M inventories omit retired collections from the unfiltered list.
    # Probe only known Hyperion aliases, then validate every returned record.
    if not matches:
        for alias in KNOWN_ALIASES:
            try:
                result = request_fn("dataset-search", {"datasetName": alias}) or []
            except InterruptedError:
                raise
            except Exception:
                continue
            if isinstance(result, dict):
                result = result.get("results") or result.get("datasets") or result.get("data") or []
            if not isinstance(result, list):
                continue
            for item in result:
                returned = _dataset_alias(item)
                if returned and _is_hyperion_dataset(item):
                    key = returned.casefold()
                    if key not in seen:
                        matches.append(item)
                        seen.add(key)
            # If this filter was ignored and returned the whole inventory,
            # there is no reason to repeat it for every known alias.
            if len(result) >= len(datasets) and len(datasets) > 0:
                break
    matches.sort(key=_dataset_priority)
    return datasets, matches


def _area_bbox(area):
    geom = area.get("geometry", area) if isinstance(area, dict) and area.get("type") == "Feature" else area
    if not isinstance(geom, dict):
        raise ValueError("area")
    kind = geom.get("type")
    coords = geom.get("coordinates") or []
    if kind == "Polygon":
        points = [p for ring in coords for p in ring]
    elif kind == "MultiPolygon":
        points = [p for poly in coords for ring in poly for p in ring]
    else:
        raise ValueError("area")
    if len(points) < 4:
        raise ValueError("area")
    xs, ys = [], []
    for point in points:
        if len(point) < 2:
            raise ValueError("area")
        x, y = float(point[0]), float(point[1])
        if not (-180 <= x <= 180 and -90 <= y <= 90):
            raise ValueError("area")
        xs.append(x); ys.append(y)
    if max(xs) - min(xs) > 180:
        raise ValueError("area")
    return geom, min(xs), min(ys), max(xs), max(ys)


def _meta_key(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


def _scene_meta(scene, *keys):
    wanted={_meta_key(k) for k in keys}
    # Direct scene fields take precedence over metadata arrays.
    for key,value in scene.items():
        if _meta_key(key) in wanted and value is not None:
            return value
    metadata=scene.get("metadata")
    if isinstance(metadata,dict):
        for key,value in metadata.items():
            if _meta_key(key) in wanted and value is not None:
                return value
    elif isinstance(metadata,list):
        for item in metadata:
            if not isinstance(item,dict): continue
            name=item.get("fieldName") or item.get("name") or item.get("key") or item.get("metadataName") or item.get("fieldLabel") or item.get("label")
            if _meta_key(name) in wanted:
                value=item.get("value") if item.get("value") is not None else item.get("valueText")
                if value is not None:return value
    return None


def _scene_date(scene):
    value = _scene_meta(scene, "acquisitionDate", "acquisition_date", "dateAcquired", "date_acquired",
                        "dateOfAcquisition", "sceneDate", "scene_date", "acquisitionTime",
                        "acquisitionDateTime", "datetime", "startTime", "timeStart",
                        "dateAcquiredUTC", "acquisition_date_utc", "acqDate", "acq_date")
    if value is None:
        value = _scene_meta(scene, "date", "dateOfImage", "imageDate")
    text = str(value or "").strip()
    if text:
        match = re.search(r"((?:19|20)\d{2})[-/]?(\d{2})[-/]?(\d{2})", text)
        if match:
            try:
                return f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
            except ValueError:
                pass

    # M2M cloud-band records commonly expose the actual acquisition date
    # under temporalCoverage rather than acquisitionDate.
    temporal = scene.get("temporalCoverage") or _scene_meta(scene, "temporalCoverage", "temporal_coverage")
    if isinstance(temporal, dict):
        for key in ("startDate", "endDate", "beginningDate", "beginDate"):
            temporal_text = str(temporal.get(key) or "").strip()
            match = re.search(r"((?:19|20)\d{2})-(\d{2})-(\d{2})", temporal_text)
            if match:
                try:
                    from datetime import date
                    return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
                except ValueError:
                    pass

    # EO-1 Hyperion entity IDs encode YYYYDDD (year + Julian day) after
    # the six-digit path/row, not YYYYMMDD. Example: 2017071 = 2017-03-12.
    for candidate in (str(scene.get("displayId") or ""), str(scene.get("entityId") or "")):
        hyperion_match = re.search(r"^EO1H\d{6}((?:19|20)\d{2})(\d{3})", candidate.upper())
        if hyperion_match:
            try:
                from datetime import date, timedelta
                year = int(hyperion_match.group(1))
                julian_day = int(hyperion_match.group(2))
                if 1 <= julian_day <= (366 if (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)) else 365):
                    return (date(year, 1, 1) + timedelta(days=julian_day - 1)).isoformat()
            except ValueError:
                pass

    # Fallback for non-Hyperion catalog identifiers that embed YYYYMMDD.
    for candidate in (str(scene.get("displayId") or ""), str(scene.get("entityId") or "")):
        match = re.search(r"(?<!\d)((?:19|20)\d{2})(\d{2})(\d{2})(?!\d)", candidate)
        if match:
            try:
                from datetime import date
                return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
            except ValueError:
                pass
        julian = re.search(r"(?<!\d)((?:19|20)\d{2})(\d{3})(?!\d)", candidate)
        if julian:
            try:
                from datetime import date, timedelta
                return (date(int(julian.group(1)), 1, 1) + timedelta(days=int(julian.group(2)) - 1)).isoformat()
            except ValueError:
                pass
    return ""


def _footprint_from_bounds(bounds):
    if not bounds:
        return None
    try:
        if isinstance(bounds, str):
            text = bounds.strip()
            if not text:
                return None
            try:
                bounds = json.loads(text)
            except Exception:
                # Some M2M metadata fields encode a simple bbox as comma-separated values.
                parts = [float(v.strip()) for v in text.split(",")]
                if len(parts) == 4:
                    bounds = parts
                else:
                    return None
        if isinstance(bounds, dict):
            for nested_key in ("spatialCoverage", "spatialBounds", "spatialBoundsWgs84", "footprint", "geometry", "boundingBox", "bbox", "bounds"):
                nested = bounds.get(nested_key)
                if nested is not None and nested is not bounds:
                    candidate = _footprint_from_bounds(nested)
                    if candidate is not None:
                        return candidate
        if isinstance(bounds, dict):
            if bounds.get("type") == "Feature" and isinstance(bounds.get("geometry"), dict):
                bounds = bounds["geometry"]
            if bounds.get("type") in ("Polygon", "MultiPolygon"):
                candidate = shape(bounds)
                return candidate if candidate.is_valid and not candidate.is_empty and candidate.area > 0 else None
            # M2M commonly returns named corner objects.
            corner_names = ("upperLeft", "upperRight", "lowerRight", "lowerLeft")
            corners = [bounds.get(k) for k in corner_names]
            if all(isinstance(c, dict) for c in corners):
                ring = [[float(c.get("longitude", c.get("lon", c.get("x")))), float(c.get("latitude", c.get("lat", c.get("y"))))] for c in corners]
                ring.append(ring[0])
                return Polygon(ring) if Polygon(ring).is_valid else None
            if all(isinstance(c, (list, tuple)) and len(c) >= 2 for c in corners):
                ring = [[float(c[0]), float(c[1])] for c in corners]
                ring.append(ring[0])
                candidate = Polygon(ring)
                return candidate if candidate.is_valid and candidate.area > 0 else None
            ul=bounds.get("upperLeft");lr=bounds.get("lowerRight")
            ll=bounds.get("lowerLeft");ur=bounds.get("upperRight")
            pair=(ul,lr) if isinstance(ul,dict) and isinstance(lr,dict) else (ll,ur) if isinstance(ll,dict) and isinstance(ur,dict) else None
            if pair:
                x1=float(pair[0].get("longitude",pair[0].get("lon")));y1=float(pair[0].get("latitude",pair[0].get("lat")))
                x2=float(pair[1].get("longitude",pair[1].get("lon")));y2=float(pair[1].get("latitude",pair[1].get("lat")))
                p=box(min(x1,x2),min(y1,y2),max(x1,x2),max(y1,y2))
                return p if p.is_valid and p.area>0 else None
            west = bounds.get("west", bounds.get("minX", bounds.get("xmin")))
            east = bounds.get("east", bounds.get("maxX", bounds.get("xmax")))
            south = bounds.get("south", bounds.get("minY", bounds.get("ymin")))
            north = bounds.get("north", bounds.get("maxY", bounds.get("ymax")))
            if None not in (west, south, east, north):
                p = box(float(west), float(south), float(east), float(north))
                return p if p.is_valid and not p.is_empty else None
            if "coordinates" in bounds:
                coords = bounds["coordinates"]
                try:
                    candidate = shape({"type": "Polygon", "coordinates": coords})
                    return candidate if candidate.is_valid and not candidate.is_empty and candidate.area > 0 else None
                except Exception:
                    return _footprint_from_bounds(coords)
        if isinstance(bounds, (list, tuple)):
            # Coordinates may already be GeoJSON-like [lon,lat] pairs.
            if bounds and isinstance(bounds[0], dict):
                pairs=[]
                for point in bounds:
                    lon=point.get("longitude",point.get("lon"));lat=point.get("latitude",point.get("lat"))
                    if lon is None or lat is None: pairs=[];break
                    pairs.append((float(lon),float(lat)))
                if pairs:
                    if pairs[0] != pairs[-1]: pairs.append(pairs[0])
                    p=Polygon(pairs)
                    return p if p.is_valid and p.area>0 else None
            if bounds and isinstance(bounds[0], (list, tuple)) and len(bounds[0]) >= 2 and isinstance(bounds[0][0], (int, float)):
                ring = [(float(p[0]), float(p[1])) for p in bounds]
                if ring[0] != ring[-1]: ring.append(ring[0])
                p = Polygon(ring)
                return p if p.is_valid and p.area > 0 else None
            if len(bounds) == 4 and all(isinstance(x, (int, float)) for x in bounds):
                west, south, east, north = map(float, bounds)
                p = box(west, south, east, north)
                return p if p.is_valid and p.area > 0 else None
        return None
    except (TypeError, ValueError, KeyError):
        return None


def _spherical_area(geom):
    # Same spherical ring-area approximation used by GeoSat's EMIT review module.
    import math
    if geom.is_empty:
        return 0.0
    if geom.geom_type == "Polygon":
        def ring(coords):
            pts = list(coords)
            return abs(sum(math.radians(x2-x1) * (math.sin(math.radians(y1))+math.sin(math.radians(y2)))
                           for (x1,y1),(x2,y2) in zip(pts, pts[1:]))) / 2
        return max(0.0, ring(geom.exterior.coords) - sum(ring(r.coords) for r in geom.interiors))
    if hasattr(geom, "geoms"):
        return sum(_spherical_area(g) for g in geom.geoms)
    return 0.0


def _option_size(option):
    scales={"b":1,"byte":1,"bytes":1,"kb":1000,"kib":1024,"mb":1000**2,"mib":1024**2,
            "gb":1000**3,"gib":1024**3,"tb":1000**4,"tib":1024**4}
    for key in ("filesize", "fileSize", "size", "sizeBytes", "downloadSize"):
        value = option.get(key)
        if value is None: continue
        try:
            if float(value) >= 0: return int(float(value))
        except (TypeError, ValueError):
            match=re.match(r"\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)\s*$",str(value))
            if match:
                unit=match.group(2).casefold()
                if unit in scales: return int(float(match.group(1))*scales[unit])
    return None


def _level_key(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())

def _truthy(value):
    if isinstance(value, bool): return value
    if isinstance(value, (int, float)): return value != 0
    return str(value or "").strip().casefold() in ("true", "1", "yes", "available")


def _is_spectral_product(name, download_system=""):
    text = _level_key(name)
    system = _level_key(download_system)
    # The M2M downloadSystem field varies by archive product and can be a
    # provider-specific code (not only DDS/ZIP).  Product identity is the
    # deciding factor; explicitly non-raster browse/WMS derivatives are out.
    if any(token in text for token in ("browse", "thumbnail", "gisready", "quicklook", "wms")):
        return False
    if any(token in system for token in ("wms", "browse", "thumbnail", "quicklook")):
        return False
    # M2M product labels may include "EO-1 ALI" even when a mixed catalog
    # result was returned. Never expose ALI products in the Hyperion picker.
    if "eo1ali" in text or "advancedlandimager" in text or re.search(r"(^|[^a-z])ali([^a-z]|$)", str(name or "").casefold()):
        return False
    return any(level in text for level in ("l1r", "l1gst", "l1t"))


def _normalize_options(options):
    out = []
    for item in options or []:
        if not isinstance(item, dict):
            continue
        pid = item.get("id") or item.get("productId") or item.get("downloadOptionId")
        if pid is None:
            continue
        product_name = str(item.get("productName") or item.get("displayName") or item.get("name") or "USGS product")
        download_system = str(item.get("downloadSystem") or item.get("downloadSystemName") or "")
        availability = item.get("available")
        if availability is None: availability = item.get("isAvailable", item.get("downloadable", False))
        direct_available = _truthy(availability)
        bulk_available = _truthy(item.get("bulkAvailable"))
        secondary_downloads = item.get("secondaryDownloads") or []
        if not isinstance(secondary_downloads, list):
            secondary_downloads = []
        secondary_available_count = sum(
            1 for child in secondary_downloads if isinstance(child, dict) and (
                _truthy(child.get("bulkAvailable")) or _truthy(child.get("available")) or
                _truthy(child.get("isAvailable")) or _truthy(child.get("downloadable"))
            )
        )
        secondary_available = secondary_available_count > 0
        out.append({
            "id": str(pid),
            "apiId": pid,
            "entityId": str(item.get("entityId") or ""),
            "productName": product_name,
            "available": bool(direct_available or bulk_available or secondary_available),
            "directAvailable": direct_available,
            "availabilityMode": "direct" if direct_available else "bulk" if bulk_available else "secondary" if secondary_available else "unavailable",
            "spectral": _is_spectral_product(product_name, download_system),
            "bulkAvailable": bulk_available,
            "downloadSystem": download_system,
            "sizeBytes": _option_size(item),
            "fileGroups": item.get("secondaryFileGroups") or item.get("fileGroups") or [],
            "secondaryDownloads": secondary_downloads,
            "secondaryDownloadCount": len(secondary_downloads),
            "secondaryAvailableCount": secondary_available_count,
            "secondaryUnavailableCount": max(0, len(secondary_downloads) - secondary_available_count),
            "secondaryAvailable": secondary_available,
        })
    # Deduplicate repeated product rows returned by some M2M catalog aliases.
    unique = {}
    for item in out:
        key = (item["entityId"], item["id"], _level_key(item["productName"]))
        unique.setdefault(key, item)
    out = list(unique.values())
    # Keep available choices first; do not invent options that M2M did not return.
    out.sort(key=lambda x: (not x["available"], 0 if "l1t" in _level_key(x["productName"]) else 1 if "l1gst" in _level_key(x["productName"]) else 2 if "l1r" in _level_key(x["productName"]) else 3, 0 if "bundle" in x["productName"].casefold() else 1, x["productName"].casefold()))
    return out


def _is_invalid_dataset_error(exc):
    text=str(exc).casefold()
    return any(code in text for code in ("invalid_dataset", "dataset_not_found", "unknown_dataset", "invalid dataset", "dataset not found", "unknown dataset"))



def _parse_band_entity_id(entity_id):
    """Parse EO-1 Hyperion cloud-band records into acquisition, band and level."""
    text = str(entity_id or "").strip()
    match = re.fullmatch(
        r"(?P<scene>EO1H[A-Z0-9]+?)_B(?P<band>\d{3})_(?P<level>L1GST|L1T|L1R)(?:[_\.]TIFF?)?",
        text, re.IGNORECASE,
    )
    if not match or not 1 <= int(match.group("band")) <= 242:
        return None
    return {
        "sceneId": match.group("scene").upper(),
        "bandNumber": int(match.group("band")),
        "processingLevel": match.group("level").upper(),
    }


def _record_band(row):
    # Preserve the provider's entity ID for requests; parse display ID as fallback.
    for value in (row.get("entityId"), row.get("displayId")):
        parsed = _parse_band_entity_id(value)
        if parsed:
            return parsed
    return None


def _record_scene_id(row):
    parsed = _record_band(row)
    if parsed:
        return parsed["sceneId"]
    for value in (row.get("displayId"), _scene_meta(row, "Entity ID"), row.get("entityId"), row.get("sceneId")):
        match = re.match(r"^(EO1H[A-Z0-9]+)(?:[_\.]|$)", str(value or ""), re.I)
        if match:
            return match.group(1).upper()
    return ""


def _is_metadata_record(row, alias):
    if _record_band(row):
        return False
    ids = " ".join(str(row.get(k) or "") for k in ("entityId", "displayId"))
    if re.search(r"(?:[_\.]|^)(?:FGDC|XML|MTL|METADATA|README|HEADER|HDR|BROWSE|THUMBNAIL|QA)(?:[_\.\s]|$)", ids, re.I):
        return True
    # Cloud band-file inventories also include ancillary/unknown file records.
    # Never present a non-band file from that collection as an imagery product.
    return "cloudbandfiles" in _level_key(alias)


def _coordinate(value, latitude):
    """Parse USGS decimal or DMS metadata; reject invalid hemispheres/ranges."""
    if value is None:
        return None
    try:
        v = float(value)
    except (ValueError, TypeError):
        m = re.fullmatch(r"""\s*(\d{1,3})\s*[°º]\s*(\d{1,2})\s*['′]\s*(\d+(?:\.\d+)?)\s*["″]?\s*([NSEW])\s*""", str(value), re.I)
        if not m:
            return None
        d, minute, second, hemisphere = m.groups()
        hemisphere = hemisphere.upper()
        if int(minute) >= 60 or float(second) >= 60 or hemisphere not in ("NS" if latitude else "EW"):
            return None
        v = (int(d) + int(minute)/60 + float(second)/3600) * (-1 if hemisphere in "SW" else 1)
    return v if (-90 <= v <= 90 if latitude else -180 <= v <= 180) else None


def _metadata_footprint(row):
    corners = []
    for prefixes in (("NW","upperLeft","UL"),("NE","upperRight","UR"),("SE","lowerRight","LR"),("SW","lowerLeft","LL")):
        values = []
        for latitude, suffixes in ((True,("Corner Lat dec","Corner Latitude dec","Lat dec","Latitude dec","Corner Latitude","Corner Lat","Latitude","Lat")),
                                    (False,("Corner Long dec","Corner Lon dec","Corner Longitude dec","Long dec","Lon dec","Longitude dec","Corner Longitude","Corner Long","Corner Lon","Longitude","Long","Lon"))):
            parsed = None
            for suffix in suffixes:
                raw = _scene_meta(row, *(prefix+" "+suffix for prefix in prefixes))
                parsed = _coordinate(raw, latitude)
                if parsed is not None:
                    break
            if parsed is None:
                return None
            values.append(parsed)
        corners.append((values[1],values[0]))
    poly=Polygon(corners)
    return poly if poly.is_valid and not poly.is_empty and poly.area>0 and poly.bounds[2]-poly.bounds[0]<180 else None


def _record_footprint(row, strict=False):
    metadata_polygon = _metadata_footprint(row)
    if metadata_polygon is not None:
        return metadata_polygon
    def explicit_polygon(value):
        if isinstance(value,str):
            try: value=json.loads(value)
            except (ValueError,TypeError): return False
        if isinstance(value,dict):
            if value.get("type") in ("Polygon","MultiPolygon"): return True
            if value.get("type")=="Feature": return explicit_polygon(value.get("geometry"))
            if all(value.get(k) is not None for k in ("upperLeft","upperRight","lowerRight","lowerLeft")): return True
            return any(explicit_polygon(value.get(k)) for k in ("geometry","spatialCoverage","footprint","coordinates") if value.get(k) is not None)
        if isinstance(value,(tuple,list)) and len(value)>=3:
            return isinstance(value[0],dict) or isinstance(value[0],(tuple,list))
        return False
    for field in ("spatialCoverage", "spatialBounds", "spatialBoundsWgs84", "footprint",
                  "geometry", "bbox", "boundingBox", "spatialExtent"):
        raw = _scene_meta(row, field)
        if strict and not explicit_polygon(raw):
            continue
        candidate = _footprint_from_bounds(raw)
        if candidate is not None and not candidate.is_empty and candidate.area>0:
            x1,y1,x2,y2 = candidate.bounds
            if -180<=x1<=x2<=180 and -90<=y1<=y2<=90:
                return candidate

    corners = []
    for names in (("upperLeft","UL","NW"),("upperRight","UR","NE"),("lowerRight","LR","SE"),("lowerLeft","LL","SW")):
        lat = _scene_meta(row, *(v+suffix for v in names for suffix in ("Latitude","Lat","CornerLatitude")))
        lon = _scene_meta(row, *(v+suffix for v in names for suffix in ("Longitude","Lon","CornerLongitude")))
        try:
            lat,lon=float(lat),float(lon)
            if not (-90<=lat<=90 and -180<=lon<=180): return None
            corners.append((lon,lat))
        except (ValueError,TypeError): return None
    poly=Polygon(corners)
    return poly if poly.is_valid and poly.area>0 else None


def _catalog_group_rank(group, aoi, pref):
    counts = []
    for level, level_group in group["levels"].items():
        if pref != "auto" and level not in (pref.upper(), "AUTO"):
            continue
        counts.append(len({int(i["bandNumber"]) for i in level_group["bandItems"]} & CALIBRATED_BANDS))
    date = next((_scene_date(r) for r in group["sceneRecords"] if _scene_date(r)), "")
    foot = group.get("_checkedFootprint")
    # Confirmed overlap first, then the number of actual calibrated band records.
    return (bool(foot is not None and foot.intersects(aoi)), max(counts, default=0), date, group["sceneId"])


def _scene_search_pages(request_fn, dataset_name, base_payload, page_size=1000, max_records=50000, stop_cb=None, progress_cb=None, enough_cb=None):
    """Read every M2M scene-search page (startingNumber is 1-indexed)."""
    all_rows = []
    pages = []
    seen = set()
    start_number = 1
    total_hits = None
    truncated = False
    stopped_at_target = False
    cancelled = False
    while start_number <= max_records:
        if stop_cb and stop_cb():
            cancelled = True
            break
        payload = dict(base_payload)
        payload["maxResults"] = min(page_size, max_records - start_number + 1)
        payload["startingNumber"] = start_number
        response = request_fn("scene-search", payload) or {}
        if not isinstance(response, dict):
            response = {}
        page_rows = response.get("results") or []
        if not isinstance(page_rows, list):
            page_rows = []
        if total_hits is None:
            raw_total = response.get("totalHits")
            if raw_total is not None:
                try:
                    parsed_total = int(raw_total)
                    total_hits = parsed_total if parsed_total > 0 or not page_rows else None
                except (TypeError, ValueError):
                    total_hits = None
        new_rows = 0
        for row in page_rows:
            if not isinstance(row, dict):
                continue
            entity = str(row.get("entityId") or row.get("displayId") or "")
            key = entity or json.dumps(row, sort_keys=True, default=str)
            if key in seen:
                continue
            seen.add(key)
            all_rows.append(row)
            new_rows += 1
        try:
            next_record = int(response.get("nextRecord") or 0)
        except (TypeError, ValueError):
            next_record = 0
        records_returned = len(page_rows)
        pages.append({
            "startingNumber": start_number,
            "recordsReturned": records_returned,
            "newRecords": new_rows,
            "totalHits": total_hits,
            "nextRecord": next_record or None,
        })
        if progress_cb:
            progress_cb({"stage": "catalog_pagination", "datasetName": dataset_name, "pagesCompleted": len(pages), "recordsCollected": len(all_rows), "totalHits": total_hits, "scanCeiling": max_records})
        if stop_cb and stop_cb():
            cancelled = True
            break
        if not page_rows or records_returned == 0:
            if total_hits is not None and len(all_rows) < total_hits: truncated = True
            break
        if enough_cb and enough_cb(page_rows) and (total_hits is None or len(all_rows) < total_hits):
            stopped_at_target = True
            truncated = True
            break
        if total_hits is not None and len(all_rows) >= total_hits:
            break
        if next_record > start_number:
            next_start = next_record
        else:
            next_start = start_number + records_returned
        if next_start <= start_number or new_rows == 0:
            truncated = True
            break
        start_number = next_start
        if start_number > max_records:
            truncated = total_hits is None or len(all_rows) < total_hits
            break
        if total_hits is not None and records_returned < payload["maxResults"] and len(all_rows) >= total_hits:
            break
    if total_hits is not None and len(all_rows) < total_hits and len(all_rows) >= max_records:
        truncated = True
    elif total_hits is None and len(all_rows) >= max_records:
        truncated = True
    return all_rows, {
        "totalHits": int(total_hits if total_hits is not None else len(all_rows)),
        "totalHitsKnown": total_hits is not None,
        "recordsCollected": len(all_rows),
        "pageCount": len(pages),
        "pages": pages,
        "truncated": bool(truncated),
        "cancelled": bool(cancelled),
        "maxRecords": max_records,
        "stoppedAtRequestedSceneTarget": stopped_at_target,
    }


def _option_level(option):
    text = _level_key(option.get("productName") or "")
    if "l1gst" in text or "level1gst" in text:
        return "L1GST"
    if "l1t" in text or "level1t" in text:
        return "L1T"
    if "l1r" in text or "level1r" in text:
        return "L1R"
    return ""


def _select_band_option(options, level):
    """Choose one actual per-entity product ID; prefer explicit file-group mapping."""
    candidates = [
        option for option in (options or [])
        if isinstance(option, dict) and option.get("spectral")
        and _option_level(option) == str(level).upper()
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda option: (
        not bool(option.get("available")),
        not bool(option.get("directAvailable")),
        not bool(option.get("fileGroups")),
        -int(option.get("sizeBytes") or 0),
        str(option.get("id") or ""),
    ))
    return candidates[0]


def search_scenes(request_fn, area, start_date, end_date, limit=50, level_preference="auto", stop_cb=None, progress_cb=None, defer_options=False, coverage_index=None, require_verified_location=False):
    started = time.perf_counter()
    timings = {}
    def check_stop():
        if stop_cb and stop_cb():
            raise InterruptedError("Hyperion search stopped by user")
    def emit(stage, **details):
        if progress_cb:
            progress_cb({"stage": stage, **details})
    def guarded_request(endpoint, payload=None):
        check_stop()
        stamp = time.perf_counter()
        result = request_fn(endpoint, payload or {})
        elapsed = time.perf_counter() - stamp
        timings[endpoint] = timings.get(endpoint, 0.0) + elapsed
        return result
    check_stop()
    geom, west, south, east, north = _area_bbox(area)
    start = max(str(start_date), MISSION_START)
    end = min(str(end_date), MISSION_END)
    if start > end:
        return {"provider": "USGS M2M", "dataset": None, "count": 0, "rows": [],
                "message": "Hyperion archive covers 2001-05-01 through 2017-03-13; selected dates do not overlap the mission.",
                "diagnostics": {"dateStart": start, "dateEnd": end, "pages": [], "recordsCollected": 0}}

    aoi = shape(geom)
    coverage_loader = coverage_index if callable(coverage_index) else None
    coverage_index = {} if coverage_loader else (coverage_index or {})
    coverage_matches = coverage_index.get("matches", {})
    footprint_stats = {"coverageIndexStatus": coverage_index.get("status", "not_requested"),
                       "coverageIndexMatches": len(coverage_matches), "metadataQueries": 0,
                       "metadataRecovered": 0, "metadataErrors": [], "excludedUnverified": 0}
    pref = str(level_preference or "auto").casefold()
    wanted_count = max(1, min(int(limit or 50), 50000))
    discovery_started = time.perf_counter()
    emit("dataset_discovery", message="Discovering Hyperion collections")
    datasets, matches = discover_hyperion_datasets(guarded_request)
    timings["dataset_discovery"] = time.perf_counter() - discovery_started
    discovered_aliases = [_dataset_alias(d) for d in matches if _dataset_alias(d)]
    # Do not probe every historical alias after a valid collection inventory was
    # returned. That caused needless sequential M2M calls and multi-minute waits.
    # Use the explicit fallback list only when discovery returned no Hyperion alias.
    targets = list(discovered_aliases) if discovered_aliases else list(KNOWN_ALIASES)
    emit("catalog_search", datasetAliases=targets)

    base_payload = {
        "sceneFilter": {
            "spatialFilter": {"filterType": "mbr", "lowerLeft": {"longitude": west, "latitude": south},
                              "upperRight": {"longitude": east, "latitude": north}},
            "acquisitionFilter": {"start": start, "end": end},
        },
        "metadataType": "full",
    }

    dataset_name = ""
    dataset_names = []
    scenes = []
    search_cancelled = False
    search_diag = None
    dataset_alias_fallback = False
    attempted = list(targets)
    rejected_non_hyperion = 0
    last_error = None
    dataset_searches = []
    dataset_search_errors = []
    scene_search_started = time.perf_counter()
    page_states = {}
    progress_lock = threading.Lock()
    def aggregate_progress(patch):
        if not progress_cb:
            return
        with progress_lock:
            page_states[patch.get("datasetName")] = dict(patch)
            scanned = sum(int(x.get("recordsCollected") or 0) for x in page_states.values())
            pages = sum(int(x.get("pagesCompleted") or 0) for x in page_states.values())
            known = len(page_states) == len(targets) and all(x.get("totalHits") is not None for x in page_states.values())
            total = sum(int(x.get("totalHits") or 0) for x in page_states.values()) if known else None
            capped = sum(min(int(x.get("totalHits") or 0), int(x.get("scanCeiling") or 50000)) for x in page_states.values()) if known else None
            elapsed = time.perf_counter() - scene_search_started
            estimate = round(max(0, capped-scanned)*elapsed/max(1,scanned)) if capped is not None and scanned else None
            progress_cb({"stage":"catalog_pagination","pagesCompleted":pages,"recordsCollected":scanned,
                         "totalHits":total,"estimatedRemainingSeconds":estimate})
    
    def search_one_dataset(alias):
        # Incremental catalog evidence. Never count metadata or out-of-range records
        # as a scene. A complete calibrated level is necessary to stop early.
        candidate_bands = {}
        candidate_foot = {}
        scanned_pages = 0
        targeted_attempted = False
        def enough(page):
            nonlocal scanned_pages, coverage_loader, coverage_matches
            scanned_pages += 1
            if not defer_options or "cloudbandfiles" not in _level_key(alias):
                return False
            if coverage_loader and any(_record_band(r) and _record_footprint(r, strict=require_verified_location) is None for r in page if isinstance(r,dict)):
                emit("coverage_index", message="Checking official USGS coverage polygons")
                result = coverage_loader()
                coverage_loader = None
                coverage_matches = result.get("matches", {})
                footprint_stats["coverageIndexStatus"] = result.get("status","unknown")
                footprint_stats["coverageIndexMatches"] = len(coverage_matches)
            for row in page:
                if not isinstance(row, dict):
                    continue
                parsed = _record_band(row)
                if not parsed or (pref != "auto" and parsed["processingLevel"].casefold() != pref):
                    continue
                dt = _scene_date(row)
                if not dt or not start <= dt <= end:
                    continue
                key = (parsed["sceneId"], parsed["processingLevel"])
                if parsed["sceneId"] not in candidate_foot or candidate_foot[parsed["sceneId"]] is None:
                    foot = _record_footprint(row, strict=require_verified_location)
                    if foot is None and parsed["sceneId"] in coverage_matches:
                        foot = shape(coverage_matches[parsed["sceneId"]])
                    if foot is not None:
                        candidate_foot[parsed["sceneId"]] = bool(foot.intersects(aoi))
                    else:
                        candidate_foot.setdefault(parsed["sceneId"], None)
                if candidate_foot.get(parsed["sceneId"]) is False:
                    continue
                candidate_bands.setdefault(key, set()).add(parsed["bandNumber"])
            # Prefer geographically verified acquisitions. If no footprint
            # is supplied after five pages, allow complete provisional catalog
            # candidates but never claim that their AOI match was verified.
            complete = {sid for (sid, _), bands in candidate_bands.items()
                        if CALIBRATED_BANDS <= bands and candidate_foot.get(sid) is True}
            if len(complete) >= wanted_count:
                return True
            if require_verified_location and coverage_matches and not targeted_attempted:
                return True  # pause broad scan to try a provider metadata filter
            provisional = {sid for (sid, _), bands in candidate_bands.items()
                           if CALIBRATED_BANDS <= bands and candidate_foot.get(sid) is None}
            return scanned_pages >= 5 and not coverage_matches and len(complete | provisional) >= wanted_count
        try:
            candidate_scenes, candidate_diag = _scene_search_pages(
                guarded_request, alias, dict(base_payload, datasetName=alias),
                page_size=1000,
                max_records=max(50000, min(500000, max(1, int(limit or 50)) * 250)),
                stop_cb=stop_cb, progress_cb=aggregate_progress,
                enough_cb=enough if defer_options else None,
            )
            if require_verified_location and coverage_matches and "cloudbandfiles" in _level_key(alias):
                targeted_attempted = True
                # The cloud inventory appears to ignore AOI on geography-less band
                # rows. Ask for actual coverage-map acquisition prefixes using a
                # discovered metadata filter. If unsupported/ignored, do not rely
                # on it; resume bounded catalog scan and local geometry checks.
                def complete_ids(records):
                    counts = {}
                    for r in records:
                        b = _record_band(r)
                        if b and b["sceneId"] in coverage_matches and (pref=="auto" or b["processingLevel"].casefold()==pref):
                            counts.setdefault((b["sceneId"],b["processingLevel"]),set()).add(b["bandNumber"])
                    return {k[0] for k,v in counts.items() if CALIBRATED_BANDS<=v}
                desired = min(wanted_count,len(coverage_matches))
                if len(complete_ids(candidate_scenes)) < desired:
                    try:
                        filters = guarded_request("dataset-filters", {"datasetName":alias}) or []
                        if isinstance(filters,dict): filters=filters.get("filters") or filters.get("results") or []
                        field = next((f for f in filters if isinstance(f,dict) and
                                      _meta_key(f.get("fieldLabel") or f.get("fieldName") or "") in ("filename","entityid")),None)
                        if not field or not field.get("id"): raise ValueError("No File Name/Entity ID metadata filter returned")
                        ids = sorted(coverage_matches, key=lambda sid:_scene_date({"entityId":sid}),reverse=True)
                        scoped_rows=[]; scoped_diags=[]
                        for offset in range(0,min(len(ids),max(20,min(100,wanted_count*2))),5):
                            check_stop()
                            subset=ids[offset:offset+5]
                            filters=[{"filterType":"value","filterId":field["id"],"operand":"like","value":sid+"%"} for sid in subset]
                            scoped_payload=dict(base_payload,datasetName=alias)
                            scoped_payload["sceneFilter"]={**base_payload["sceneFilter"],"metadataFilter":{"filterType":"or","childFilters":filters}}
                            found,diag=_scene_search_pages(guarded_request,alias,scoped_payload,page_size=1000,max_records=3000,
                                                          stop_cb=stop_cb,progress_cb=aggregate_progress)
                            if found and not any(_record_scene_id(r) in subset for r in found):
                                raise ValueError("Provider did not return scoped acquisition IDs")
                            scoped_rows.extend(r for r in found if _record_scene_id(r) in subset)
                            scoped_diags.append(diag)
                            if len(complete_ids(candidate_scenes+scoped_rows))>=desired: break
                        footprint_stats["targetedMetadataSearch"]={"filterId":str(field["id"]),"returnedMatchingRecords":len(scoped_rows)}
                        candidate_scenes.extend(scoped_rows)
                        if len(complete_ids(candidate_scenes))>=desired:
                            candidate_diag["stoppedAtRequestedSceneTarget"]=True
                            candidate_diag["truncated"]=True
                    except InterruptedError: raise
                    except Exception as exc:
                        footprint_stats["targetedMetadataSearch"]={"error":str(exc)[:240]}
                    if len(complete_ids(candidate_scenes)) < desired:
                        # Reset page-tracking before a bounded fallback.
                        candidate_bands.clear();candidate_foot.clear();scanned_pages=0
                        extra, diag = _scene_search_pages(guarded_request,alias,dict(base_payload,datasetName=alias),
                            page_size=1000,max_records=max(50000,min(500000,max(1,int(limit or 50))*250)),
                            stop_cb=stop_cb,progress_cb=aggregate_progress,enough_cb=enough)
                        candidate_scenes.extend(extra);candidate_diag=diag
                candidate_scenes=list({str(r.get("entityId") or r.get("displayId")):r for r in candidate_scenes}.values())
            valid = []
            rejected = 0
            for row in candidate_scenes:
                if _is_hyperion_scene(row, alias):
                    item = dict(row)
                    item["__geosatDatasetAlias"] = alias
                    valid.append(item)
                else:
                    rejected += 1
            return alias, valid, candidate_diag, rejected, None
        except InterruptedError:
            raise
        except Exception as exc:
            return alias, [], {}, 0, str(exc)[:300]

    # Search all discovered Hyperion collections, not just the first collection
    # that returns a scene. Public scene-level entities and cloud-band entities
    # can be complementary; merging both is necessary for full band inspection.
    alias_results = {}
    with ThreadPoolExecutor(max_workers=min(2, max(1, len(targets))), thread_name_prefix="GeoSat-HypCatalog") as pool:
        future_map = {pool.submit(search_one_dataset, alias): alias for alias in targets}
        for future in as_completed(future_map):
            alias = future_map[future]
            try:
                alias, candidate_scenes, candidate_diag, rejected, error = future.result()
                alias_results[alias] = (candidate_scenes, candidate_diag, rejected, error)
            except InterruptedError:
                search_cancelled = True
                alias_results[alias] = ([], {"cancelled": True, "pages": [], "pageCount": 0}, 0, "")

    for alias in targets:
        candidate_scenes, candidate_diag, rejected, error = alias_results.get(alias, ([], {}, 0, ""))
        rejected_non_hyperion += rejected
        if error:
            last_error = error
            dataset_search_errors.append({"dataset": alias, "error": error})
        else:
            dataset_searches.append({
                "dataset": alias,
                "recordsCollected": len(candidate_scenes),
                "pageCount": int(candidate_diag.get("pageCount") or 0),
                "totalHits": candidate_diag.get("totalHits"),
                "totalHitsKnown": bool(candidate_diag.get("totalHitsKnown")),
                "truncated": bool(candidate_diag.get("truncated")),
                "cancelled": bool(candidate_diag.get("cancelled")),
                "stoppedAtRequestedSceneTarget": bool(candidate_diag.get("stoppedAtRequestedSceneTarget")),
                "error": "",
            })
            scenes.extend(candidate_scenes)
            if candidate_scenes:
                dataset_names.append(alias)
            search_cancelled = search_cancelled or bool(candidate_diag.get("cancelled"))
    timings["scene_search_all_datasets"] = time.perf_counter() - scene_search_started
    if dataset_names:
        dataset_name = dataset_names[0]
    dataset_alias_fallback = any(alias.casefold() not in {a.casefold() for a in discovered_aliases}
                                for alias in dataset_names)
    search_diag = {
        "datasets": dataset_searches,
        "errors": dataset_search_errors,
        "pageCount": sum(int(item.get("pageCount") or 0) for item in dataset_searches),
        "pages": [page for _, diag, _, _ in alias_results.values() for page in (diag.get("pages") or [])],
        "totalHits": sum(int(item.get("totalHits") or 0) for item in dataset_searches),
        "totalHitsKnown": all(item.get("totalHitsKnown") for item in dataset_searches) if dataset_searches else False,
        "truncated": any(item.get("truncated") for item in dataset_searches),
        "cancelled": bool(search_cancelled),
    }
    if not dataset_name:
        if last_error and not search_diag.get("datasets"):
            raise ValueError("USGS M2M returned no valid EO-1 Hyperion dataset alias; " + last_error)
        return {
            "provider": "USGS M2M", "dataset": None, "datasets": [], "count": 0, "rows": [],
            "searchStatus": "cancelled" if search_cancelled else "complete",
            "datasetMatches": len(matches), "datasetAliases": discovered_aliases,
            "attemptedDatasets": attempted, "rejectedNonHyperionScenes": rejected_non_hyperion,
            "optionsError": last_error,
            "diagnostics": {"dateStart": start, "dateEnd": end, "recordsCollected": 0,
                            "search": search_diag,
                            "pages": search_diag.get("pages", []),
                            "totalHits": search_diag.get("totalHits", 0),
                            "timingsSeconds": {k: round(v, 3) for k, v in timings.items()},
                            "cancelled": bool(search_cancelled),
                            "truncated": bool(search_diag.get("truncated"))},
        }

    # Cloud-band collections return one catalog record per individual band.
    # Group those records by acquisition and processing level before presenting
    # them as a scene to the user.
    groups = {}
    excluded_metadata = 0
    metadata_records = {}
    rejected_date = 0
    rejected_location = 0
    missing_date = 0
    missing_geometry = 0
    # Keep a bounded sample of entity IDs and filter evidence, without credentials or links.
    samples = []
    for scene in scenes:
        entity = str(scene.get("entityId") or scene.get("displayId") or "").strip()
        if not entity:
            continue
        dataset_alias = str(scene.get("__geosatDatasetAlias") or dataset_name)
        parsed = _record_band(scene)
        canonical = _record_scene_id(scene)
        if len(samples) < 12:
            sample_foot = _record_footprint(scene, strict=require_verified_location)
            samples.append({"entityId": entity, "date": _scene_date(scene), "dataset": dataset_alias,
                            "hasFootprint": sample_foot is not None,
                            "intersectsAOI": bool(sample_foot.intersects(aoi)) if sample_foot is not None else None,
                            "metadataRecord": _is_metadata_record(scene, dataset_alias)})
        if _is_metadata_record(scene, dataset_alias):
            excluded_metadata += 1
            if canonical:
                metadata_records.setdefault(canonical, []).append(scene)
            continue
        if parsed:
            scene_id = parsed["sceneId"]
            level = parsed["processingLevel"]
            group = groups.setdefault(scene_id, {"sceneId": scene_id, "levels": {}, "sceneRecords": [], "_sceneRecordKeys": set()})
            level_group = group["levels"].setdefault(level, {"level": level, "bandItems": [], "sceneItems": [], "_bandByEntity": {}, "_sceneByEntity": {}})
            item = level_group["_bandByEntity"].get(entity)
            if item is None:
                item = {
                    "entityId": entity,
                    "displayId": str(scene.get("displayId") or entity),
                    "bandNumber": parsed["bandNumber"],
                    "processingLevel": level,
                    "datasetNames": [dataset_alias],
                    "raw": scene,
                    "options": [],
                    "selectedProductId": "",
                    "downloadable": False,
                }
                level_group["_bandByEntity"][entity] = item
                level_group["bandItems"].append(item)
            elif dataset_alias not in item["datasetNames"]:
                item["datasetNames"].append(dataset_alias)
        else:
            scene_id = canonical or entity
            group = groups.setdefault(scene_id, {"sceneId": scene_id, "levels": {}, "sceneRecords": [], "_sceneRecordKeys": set()})
            level = str(_scene_meta(scene, "processingLevel", "productType") or "AUTO").upper()
            level_group = group["levels"].setdefault(level, {"level": level, "bandItems": [], "sceneItems": [], "_bandByEntity": {}, "_sceneByEntity": {}})
            item = level_group["_sceneByEntity"].get(entity)
            if item is None:
                item = {"entityId": entity, "displayId": str(scene.get("displayId") or entity),
                        "datasetNames": [dataset_alias], "raw": scene, "options": []}
                level_group["_sceneByEntity"][entity] = item
                level_group["sceneItems"].append(item)
            elif dataset_alias not in item["datasetNames"]:
                item["datasetNames"].append(dataset_alias)
        record_key = (dataset_alias, entity)
        if record_key not in group["_sceneRecordKeys"]:
            group["sceneRecords"].append(scene)
            group["_sceneRecordKeys"].add(record_key)

    # Attach ancillary metadata only to a genuine acquisition. Do not allow it
    # to become a selectable scene or to generate a raster download request.
    for sid, records in metadata_records.items():
        if sid in groups:
            groups[sid]["sceneRecords"].extend(records)
    group_items = []
    for group in groups.values():
        # Validate acquisition dates and actual footprints locally; do not silently
        # trust a catalog filter when a record demonstrably violates it.
        dates = [_scene_date(r) for r in group["sceneRecords"]
                 if not _is_metadata_record(r, str(r.get("__geosatDatasetAlias") or ""))]
        dates = [d for d in dates if d]
        if defer_options and dates and not all(start <= d <= end for d in dates):
            rejected_date += 1
            continue
        if not dates:
            missing_date += 1
        if defer_options and not any(
            level["sceneItems"] or any(int(item["bandNumber"]) in CALIBRATED_BANDS for item in level["bandItems"])
            for level in group["levels"].values()):
            continue
        foot = next((f for r in group["sceneRecords"] if (f := _record_footprint(r, strict=require_verified_location)) is not None), None)
        footprint_source = "USGS scene catalog" if foot is not None else None
        if foot is None and group["sceneId"] in coverage_matches:
            foot = shape(coverage_matches[group["sceneId"]])
            footprint_source = "USGS coverage shapefile"
        if foot is None and require_verified_location and not search_cancelled and footprint_stats["metadataQueries"] < 24:
            # Actual identifiers only, including attached ancillary records;
            # do not use arbitrary band locations or infer location from path/row.
            refs = [(str(r.get("__geosatDatasetAlias") or dataset_name), str(r.get("entityId") or ""))
                    for r in group["sceneRecords"] if not _record_band(r)]
            refs += [(str(group["sceneRecords"][0].get("__geosatDatasetAlias") or dataset_name),
                      str(group["sceneRecords"][0].get("entityId") or ""))] if group["sceneRecords"] else []
            for alias, eid in list(dict.fromkeys(refs))[:2]:
                if not eid or footprint_stats["metadataQueries"] >= 24: break
                check_stop()
                footprint_stats["metadataQueries"] += 1
                emit("footprint_verification", checked=footprint_stats["metadataQueries"])
                try:
                    detail = guarded_request("scene-metadata", {"datasetName": alias, "entityId": eid, "metadataType": "full"})
                    if isinstance(detail, dict):
                        identity = _record_scene_id(detail)
                        if identity and identity != group["sceneId"]: continue
                        foot = _record_footprint(detail, strict=True)
                        if foot is not None:
                            footprint_source = "USGS scene-metadata"
                            footprint_stats["metadataRecovered"] += 1
                            break
                except InterruptedError:
                    raise
                except Exception as exc:
                    if len(footprint_stats["metadataErrors"]) < 8:
                        footprint_stats["metadataErrors"].append(str(exc)[:240])
        if foot is not None and not foot.intersects(aoi):
            rejected_location += 1
            continue
        if foot is None:
            missing_geometry += 1
            if require_verified_location:
                footprint_stats["excludedUnverified"] += 1
                continue
        elif require_verified_location and _spherical_area(aoi.intersection(foot)) <= 0:
            rejected_location += 1
            continue
        group["_checkedFootprint"] = foot
        group["_footprintSource"] = footprint_source
        # A requested explicit level excludes groups with no catalog evidence
        # for that level (public scene records with AUTO may still expose it).
        if defer_options and pref != "auto" and not any(
            key.upper() in (pref.upper(), "AUTO") or level["sceneItems"]
            for key, level in group["levels"].items()
        ):
            continue
        group_items.append(group)
    eligible_count = len(group_items)
    for group in group_items:
        group.pop("_sceneRecordKeys", None)
        for level_group in group["levels"].values():
            level_group.pop("_bandByEntity", None)
            level_group.pop("_sceneByEntity", None)
    def group_date(group):
        for record in group.get("sceneRecords", []):
            value = _scene_date(record)
            if value:
                return value
        return _scene_date({"entityId": group.get("sceneId", "")})
    group_items.sort(key=lambda group: _catalog_group_rank(group, aoi, pref), reverse=True)
    max_groups = wanted_count
    group_items = group_items[:max_groups]

    entity_to_targets = {}
    entity_ids_by_dataset = {}
    for group in group_items:
        for level_group in group["levels"].values():
            for item in level_group["bandItems"] + level_group["sceneItems"]:
                for alias in item.get("datasetNames") or [dataset_name]:
                    key = (alias, item["entityId"])
                    entity_to_targets.setdefault(key, []).append(item)
                    entity_ids_by_dataset.setdefault(alias, []).append(item["entityId"])
    entity_ids_by_dataset = {alias: list(dict.fromkeys(ids)) for alias, ids in entity_ids_by_dataset.items()}
    entity_count = sum(len(ids) for ids in entity_ids_by_dataset.values())
    options_error = None
    if search_cancelled:
        permissions = {}
        can_download = False
        options_error = "Search stopped before product discovery completed."
    else:
        permissions = guarded_request("permissions", {})
    permission_text = " ".join(_flatten_strings(permissions)).casefold()
    can_download = can_download if search_cancelled else "download" in permission_text
    option_count = 0
    option_count_lock = threading.Lock()
    option_batches = []
    if entity_count and can_download and not defer_options:
        # Query each collection with its own entity IDs. Public scene records
        # and cloud-band records may share an acquisition but expose different
        # downloadable assets. Merge options onto the shared band/scene item.
        def fetch_option_batch(batch, dataset_alias, depth=0):
            nonlocal option_count, options_error
            try:
                check_stop()
                raw_options = guarded_request("download-options", {
                    "datasetName": dataset_alias,
                    "entityIds": batch,
                    "includeSecondaryFileGroups": True,
                }) or []
                check_stop()
                option_list = raw_options if isinstance(raw_options, list) else (
                    raw_options.get("downloadOptions") or raw_options.get("results") or raw_options.get("data") or []
                )
                normalized = _normalize_options(option_list)
                for option in normalized:
                    option["datasetName"] = dataset_alias
                with option_count_lock:
                    option_count += len(normalized)
                by_entity = {}
                for option in normalized:
                    if option.get("entityId"):
                        by_entity.setdefault(str(option["entityId"]), []).append(option)
                for entity in batch:
                    for target in entity_to_targets.get((dataset_alias, entity), []):
                        existing = target.setdefault("options", [])
                        known = {(str(o.get("id")), str(o.get("datasetName"))) for o in existing}
                        for option in by_entity.get(entity, []):
                            option_key = (str(option.get("id")), str(option.get("datasetName")))
                            if option_key not in known:
                                existing.append(option)
                                known.add(option_key)
                missing = [entity for entity in batch if not by_entity.get(entity)]
                option_batches.append({
                    "datasetName": dataset_alias,
                    "requestedEntityCount": len(batch), "optionCount": len(normalized),
                    "missingEntityCount": len(missing), "error": "",
                })
                # Some M2M deployments silently cap the number of entity IDs
                # accepted by download-options. Retry only missing IDs once.
                if missing and len(batch) > 50 and depth < 1:
                    for sub_offset in range(0, len(missing), 50):
                        fetch_option_batch(missing[sub_offset:sub_offset + 50], dataset_alias, depth + 1)
            except InterruptedError:
                raise
            except Exception as exc:
                error_text = str(exc)[:300]
                option_batches.append({"datasetName": dataset_alias,"requestedEntityCount": len(batch), "optionCount": 0,
                                       "missingEntityCount": len(batch), "error": error_text})
                if len(batch) > 1 and depth < 4:
                    midpoint = max(1, len(batch) // 2)
                    fetch_option_batch(batch[:midpoint], dataset_alias, depth + 1)
                    fetch_option_batch(batch[midpoint:], dataset_alias, depth + 1)
                else:
                    options_error = options_error or error_text
        option_started = time.perf_counter()
        batches = [(alias, ids[offset:offset + 100])
                   for alias, ids in entity_ids_by_dataset.items()
                   for offset in range(0, len(ids), 100)]
        try:
            with ThreadPoolExecutor(max_workers=3, thread_name_prefix="GeoSat-HypOptions") as pool:
                futures = [pool.submit(fetch_option_batch, batch, alias) for alias, batch in batches]
                for future in as_completed(futures):
                    if stop_cb and stop_cb():
                        raise InterruptedError("Hyperion search stopped by user")
                    future.result()
                    emit("product_discovery", batchesCompleted=sum(1 for f in futures if f.done()),
                         batchesTotal=len(futures), entities=entity_count)
        except InterruptedError:
            search_cancelled = True
            options_error = options_error or "Search stopped during product discovery."
        timings["product_discovery"] = time.perf_counter() - option_started
    elif entity_count and not search_cancelled and not can_download:
        options_error = "USGS M2M account is authenticated but does not have Download/Order permission."

    pref = str(level_preference or "auto").casefold()
    aoi = shape(geom)
    denom = _spherical_area(aoi)
    out = []
    calibrated_set = set(list(range(8, 58)) + list(range(77, 225)))
    for group in group_items:
        scene_id = group["sceneId"]
        representative = group["sceneRecords"][0] if group.get("sceneRecords") else {}
        foot_geom = group.get("_checkedFootprint")
        coverage = None
        foot = mapping(foot_geom) if foot_geom is not None else None
        if foot_geom is not None and denom > 0:
            coverage = round(max(0.0, min(100.0, _spherical_area(aoi.intersection(foot_geom)) / denom * 100)), 2)
        cloud = _scene_meta(representative, "cloudCover", "cloudCoverFull") if representative else None
        try:
            cloud = float(cloud) if cloud is not None and 0 <= float(cloud) <= 100 else None
        except (TypeError, ValueError):
            cloud = None

        group_options = []
        for level, level_group in sorted(group["levels"].items()):
            band_items = level_group["bandItems"]
            scene_items = level_group["sceneItems"]
            catalog_bands = sorted({int(item["bandNumber"]) for item in band_items})
            downloadable_bands = []
            systems = set()
            selected_ids = []
            total_size = 0
            for item in band_items:
                selected = _select_band_option(item.get("options", []), level)
                if selected and selected.get("available"):
                    item["selectedProductId"] = str(selected.get("apiId") or selected.get("id") or "")
                    item["selectedOption"] = selected
                    item["downloadable"] = bool(item["selectedProductId"])
                    downloadable_bands.append(int(item["bandNumber"]))
                    if selected.get("downloadSystem"):
                        systems.add(str(selected["downloadSystem"]))
                    if selected.get("sizeBytes"):
                        total_size += int(selected["sizeBytes"])
                    selected_ids.append(item["selectedProductId"])
                item.pop("raw", None)
                item["optionIds"] = [str(o.get("id")) for o in item.get("options", []) if o.get("id")]
                item["options"] = [
                    {k: o.get(k) for k in ("id", "apiId", "productName", "available", "directAvailable",
                                           "bulkAvailable", "downloadSystem", "sizeBytes", "fileGroups",
                                           "secondaryDownloadCount", "secondaryAvailableCount")}
                    for o in item.get("options", [])
                ]
            calibrated_catalog = sorted(set(catalog_bands) & calibrated_set)
            calibrated_available = sorted(set(downloadable_bands) & calibrated_set)
            level_options = []
            if band_items:
                group_option = {
                    "id": level,
                    "apiId": level,
                    "entityId": scene_id,
                    "productName": f"EO-1 Hyperion {level} full band set",
                    "available": bool(downloadable_bands),
                    "pendingVerification": bool(defer_options and can_download and not search_cancelled and calibrated_catalog),
                    "processingLevel": level,
                    "directAvailable": bool(downloadable_bands),
                    "spectral": True,
                    "downloadSystem": ", ".join(sorted(systems)),
                    "sizeBytes": total_size or None,
                    "fileGroups": sorted({str(fg) for item in band_items for opt in item.get("options", [])
                                          for fg in (opt.get("fileGroups") or [])}),
                    "bandItems": band_items,
                    "sceneItems": [{k: item[k] for k in ("entityId", "datasetNames")} for item in scene_items] if defer_options else [],
                    "parentRefs": [{"entityId": str(r.get("entityId")), "datasetName": str(r.get("__geosatDatasetAlias") or dataset_name)}
                        for r in group["sceneRecords"] if r.get("entityId") and
                        (_is_metadata_record(r, str(r.get("__geosatDatasetAlias") or dataset_name)) and
                         re.search(r"(?:_|\.)FGDC(?:$|[_\.])", str(r.get("entityId")), re.I))][:4],
                    "catalogBandNumbers": catalog_bands,
                    "availableBandNumbers": sorted(set(downloadable_bands)),
                    "catalogBandCount": len(catalog_bands),
                    "availableBandCount": len(set(downloadable_bands)),
                    "calibratedCatalogBandCount": len(calibrated_catalog),
                    "calibratedAvailableBandCount": len(calibrated_available),
                    "expectedCalibratedBandCount": 198,
                    "missingCalibratedCatalogBands": sorted(calibrated_set - set(catalog_bands)),
                    "missingCalibratedAvailableBands": sorted(calibrated_set - set(downloadable_bands)),
                    "uncalibratedAvailableBands": sorted(set(downloadable_bands) - calibrated_set),
                    "optionIds": sorted(set(selected_ids)),
                    "sourceDatasets": sorted({alias for item in band_items for alias in item.get("datasetNames", [])}),
                }
                group_options.append(group_option)
            if defer_options and scene_items and can_download and not search_cancelled:
                # Public acquisition-level archive products are not known until
                # download-options. Expose a pending choice, not a fabricated product ID.
                pending_level = (pref.upper() if pref != "auto" else (level if level in ("L1GST", "L1T", "L1R") else "AUTO"))
                if not band_items:
                    group_options.append({"id": "VERIFY-" + pending_level, "processingLevel": pending_level,
                        "productName": "Hyperion scene products — verify before download", "available": False,
                        "spectral": True, "pendingVerification": True, "sceneItems": [
                            {k: item[k] for k in ("entityId", "datasetNames")} for item in scene_items],
                        "expectedCalibratedBandCount": 198, "catalogBandCount": 0, "calibratedCatalogBandCount": 0})
            for scene_item in scene_items:
                for opt in scene_item.get("options", []):
                    cloned = dict(opt)
                    option_level = _option_level(opt) if opt.get("spectral") else ""
                    if option_level:
                        # Keep the real M2M product ID; processingLevel is only
                        # a display/filter attribute for the UI.
                        cloned["processingLevel"] = option_level
                        cloned["bandItems"] = []
                        cloned["sceneEntityId"] = scene_item["entityId"]
                        cloned["catalogBandCount"] = 0
                        cloned["availableBandCount"] = 0
                        cloned["calibratedAvailableBandCount"] = 0
                        cloned["expectedCalibratedBandCount"] = 198
                    group_options.append(cloned)
            # Remove duplicate level entries without collapsing distinct levels.
            unique_levels = {}
            for opt in group_options:
                unique_levels.setdefault(str(opt["id"]), opt)
            group_options = list(unique_levels.values())
        available_options = [o for o in group_options if o.get("available") and o.get("spectral")]
        if pref in ("l1r", "l1gst", "l1t"):
            available_for_pref = [o for o in available_options
                                  if str(o.get("processingLevel") or o.get("id", "")).casefold() == pref]
        else:
            available_for_pref = available_options
        pending_options = [o for o in group_options if o.get("pendingVerification") and o.get("spectral") and
                           (pref == "auto" or str(o.get("processingLevel") or o.get("id")).casefold() == pref)]
        pending_options.sort(key=lambda o: (int(o.get("calibratedCatalogBandCount") or 0), int(o.get("catalogBandCount") or 0)), reverse=True)
        date_value = group_date(group)
        factors = []
        if coverage is not None:
            factors.append((65, coverage / 100))
        if available_for_pref:
            factors.append((35, max((float(o.get("calibratedAvailableBandCount", 0)) / 198
                                     for o in available_for_pref), default=0)))
        if cloud is not None:
            factors.append((10, 1.0 - cloud / 100))
        weight = sum(w for w, _ in factors)
        score = round(100 * sum(w * v for w, v in factors) / weight) if weight else None
        out.append({
            "id": scene_id, "entityId": scene_id, "title": scene_id,
            "date": str(date_value or ""), "dataset": dataset_name,
            "datasets": sorted({str(record.get("__geosatDatasetAlias") or dataset_name) for record in group.get("sceneRecords", [])}),
            "cloud": cloud, "foot": foot, "coverage": coverage, "score": score,
            "scoreWeight": weight, "suggested": False,
            "options": group_options, "availableOptions": available_for_pref, "candidateOptions": pending_options,
            "downloadable": bool(available_for_pref), "selectable": bool(available_for_pref or pending_options),
            "locationVerified": bool(foot_geom is not None and foot_geom.intersects(aoi)), "footprintSource": group.get("_footprintSource"),
            "dateVerified": bool(date_value and start <= date_value <= end),
            "levelPreference": pref,
            "processingLevel": ", ".join(sorted(group["levels"])),
            "spatialResolution": 30, "spectralChannels": 198,
            "catalogBandRecordCount": sum(len(v["bandItems"]) for v in group["levels"].values()),
            "raw": representative,
        })
    eligible = [row for row in out if row["downloadable"]]
    if eligible:
        best = max(eligible, key=lambda row: (
            max((float(opt.get("calibratedAvailableBandCount", 0)) for opt in row["availableOptions"]), default=0),
            row["coverage"] if row["coverage"] is not None else -1,
            row["date"],
        ))
        best["suggested"] = True
    out.sort(key=lambda row: (row["suggested"], row["coverage"] is not None,
                              max((int(o.get("calibratedCatalogBandCount") or 0) for o in row.get("candidateOptions", [])), default=0),
                              row["score"] if row["score"] is not None else -1,
                              row["date"]), reverse=True)
    timings["total"] = time.perf_counter() - started
    emit("complete", sceneCount=len(out), timings=timings)
    return {
        "provider": "USGS M2M", "dataset": dataset_name, "datasets": dataset_names, "count": len(out),
        "searchStatus": "cancelled" if search_cancelled else "complete",
        "catalogTotalHits": int((search_diag or {}).get("totalHits") or len(scenes)),
        "catalogRecordsReturned": len(scenes), "bandRecordCount": sum(1 for s in scenes if _record_band(s)),
        "rows": out, "datasetMatches": len(matches), "datasetAliases": discovered_aliases,
        "datasetAliasFallback": dataset_alias_fallback, "attemptedDatasets": attempted,
        "rejectedNonHyperionScenes": rejected_non_hyperion,
        "optionsError": options_error, "permissions": permissions, "downloadPermission": can_download,
        "diagnostics": {
            "dateStart": start, "dateEnd": end, "dataset": dataset_name,
            "boundingBox": {"west": west, "south": south, "east": east, "north": north},
            "search": search_diag or {}, "rawSceneRecords": len(scenes),
            "groupedAcquisitions": len(out), "eligibleAcquisitionsBeforeLimit": eligible_count,
            "excludedMetadataRecords": excluded_metadata, "rejectedOutsideDateRange": rejected_date,
            "rejectedOutsideAOI": rejected_location, "acquisitionsMissingDate": missing_date,
            "acquisitionsMissingGeometry": missing_geometry, "footprintVerification": footprint_stats, "rawRecordSample": samples,
            "stoppedAtRequestedSceneTarget": any(d.get("stoppedAtRequestedSceneTarget") for d in dataset_searches),
            "productVerificationDeferred": defer_options,
            "bandRecordCount": sum(1 for s in scenes if _record_band(s)),
            "downloadOptions": {"entityCount": 0 if defer_options else entity_count, "candidateEntityCount": entity_count,
                                "deferred": defer_options, "optionCount": option_count, "batches": option_batches,
                                "error": options_error},
            "timingsSeconds": {k: round(v, 3) for k, v in timings.items()},
            "truncated": bool((search_diag or {}).get("truncated")),
            "cancelled": bool(search_cancelled or (search_diag or {}).get("cancelled")),
            "datasetAliases": discovered_aliases, "attemptedDatasets": attempted,
            "rejectedNonHyperionScenes": rejected_non_hyperion,
        },
    }


class HyperionSearchError(ValueError):
    def __init__(self, message, diagnostics):
        super().__init__(message)
        self.diagnostics = diagnostics


def search_public_scenes(request_fn, area, start_date, end_date, limit=50,
                         level_preference="auto", stop_cb=None, progress_cb=None, all_intersecting=False):
    """Production 1.0.12 path: public acquisition search, exact local intersection.
    Never use the aggregate coverage shapefile as a scene index, or enumerate
    global cloud-band records. The latter are scoped to a selected acquisition.
    """
    stamp = time.perf_counter()
    stop = stop_cb or (lambda: False)
    def emit(stage, **extra):
        if progress_cb: progress_cb({"stage": stage, **extra})
    def req(endpoint, payload):
        if stop(): raise InterruptedError("Hyperion search stopped by user")
        return request_fn(endpoint, payload)
    geom, west,south,east,north = _area_bbox(area)
    aoi=shape(geom)
    if not aoi.is_valid or aoi.is_empty or aoi.area<=0: raise ValueError("Invalid study area")
    start,end=max(str(start_date),MISSION_START),min(str(end_date),MISSION_END)
    pref=str(level_preference or "auto").lower()
    if pref not in ("auto","all","l1gst","l1t","l1r"): raise ValueError("Invalid Hyperion processing level")
    wanted=max(1,min(int(limit or 50),50000))
    # 100k public acquisitions, not 100k individual band records.
    scan_cap=100000
    diag={"route":"public_acquisition","dateStart":start,"dateEnd":end,"boundingBox":{"west":west,"south":south,"east":east,"north":north},
          "allIntersecting":bool(all_intersecting),"requestedLimit":None if all_intersecting else wanted,"scanCeiling":scan_cap,
          "attempts":[],"footprintVerification":{"excludedUnverified":0,"metadataQueries":0,"metadataRecovered":0,"metadataErrors":[]},
          "rejectedOutsideAOI":0,"rejectedOutsideDateRange":0,"rawRecordSample":[],"truncated":False,"cancelled":False}
    if start>end:
        return {"provider":"USGS M2M","rows":[],"count":0,"diagnostics":diag,"message":"Selected range is outside mission dates."}
    emit("dataset_discovery")
    try:
        _, matches=discover_hyperion_datasets(req)
    except InterruptedError: raise
    except Exception as exc:
        matches=[];diag["discoveryError"]=str(exc)[:350]
    aliases=[_dataset_alias(d) for d in matches]
    public=next((a for a in aliases if _level_key(a)=="eo1hyppub"),"eo1_hyp_pub")
    diag["datasetAliases"]=aliases
    diag["dataset"]=public
    found={}; unknown=set(); rejected=set(); wrong_dates=set(); invalid_ids=set(); record_ids=set()
    permission_error=None
    try:
        permissions=req("permissions",{})
        can_download="download" in " ".join(_flatten_strings(permissions)).casefold()
    except InterruptedError: raise
    except Exception as exc:
        permissions={};can_download=False;permission_error=str(exc)[:350]
    diag["permissionError"]=permission_error

    def process_page(page, route):
        for row in page:
            if not isinstance(row,dict): continue
            if stop(): break
            entity=str(row.get("entityId") or "").strip()
            display=str(row.get("displayId") or _scene_meta(row,"Entity ID") or entity)
            sid=_record_scene_id(row)
            if not entity or not sid or _record_band(row) or _is_metadata_record(row,public) or not _is_hyperion_scene(row,public):
                invalid_ids.add(entity or display);continue
            record_ids.add(entity)
            date=_scene_date(row)
            if not date or not start<=date<=end:
                wrong_dates.add(entity);continue
            foot=_record_footprint(row, strict=True)
            # Full metadata is expected on search. On a spatially scoped
            # response only, recover a bounded number of missing footprints.
            stats=diag["footprintVerification"]
            if foot is None and route not in ("date_only","unfiltered_catalog") and entity not in unknown and stats["metadataQueries"]<24:
                stats["metadataQueries"]+=1
                emit("footprint_verification",checked=stats["metadataQueries"])
                try:
                    details=req("scene-metadata",{"datasetName":public,"entityId":entity,"metadataType":"full"})
                    if isinstance(details,list): details={"metadata":details}
                    if isinstance(details,dict):
                        identity=_record_scene_id(details)
                        if not identity or identity==sid:
                            combined={**row,**details}
                            foot=_record_footprint(combined,strict=True)
                            if foot is not None:
                                row=combined;stats["metadataRecovered"]+=1
                except InterruptedError: raise
                except Exception as exc:
                    if len(stats["metadataErrors"])<8: stats["metadataErrors"].append(str(exc)[:250])
            if len(diag["rawRecordSample"])<12:
                diag["rawRecordSample"].append({"entityId":entity,"displayId":display,"date":date,"hasFootprint":foot is not None})
            if foot is None:
                unknown.add(entity);continue
            unknown.discard(entity)
            intersect=_spherical_area(aoi.intersection(foot))
            if intersect<=0:
                rejected.add(entity);continue
            # Preserve real M2M entityId, and display/metadata ID suffix.
            # Exact scene canonical prefix is only a grouping key.
            if sid in found: continue
            raw_cloud=_scene_meta(row,"Cloud Cover","cloudCoverFull")
            try:
                cloud=float(raw_cloud)
                if not 0<=cloud<=100: cloud=None
            except (TypeError,ValueError): cloud=None
            coverage=100*intersect/_spherical_area(aoi)
            metadata_level=str(_scene_meta(row,"Processing Level","Processing Level Available","productType") or "")
            levels=["AUTO","L1T","L1GST","L1R","ALL"] if pref=="auto" else ["ALL","L1T","L1GST","L1R"] if pref=="all" else [pref.upper()]
            # These are REQUEST preferences only, not catalog-confirmed products.
            # Actual IDs/options must be discovered before submitting downloads.
            if pref=="auto" and "l1t" not in _level_key(metadata_level): levels=["AUTO","L1GST","L1T","L1R","ALL"]
            choices=[{"id":"VERIFY-"+level,"processingLevel":level,"productName":"Verify available scene product",
                      "spectral":True,"available":False,"pendingVerification":bool(can_download),"publicScenePlan":True,
                      "sceneItems":[{"entityId":entity,"datasetNames":[public],"displayId":display}],
                      "expectedCalibratedBandCount":198,"catalogBandCount":None,"calibratedCatalogBandCount":None}
                     for level in levels]
            found[sid]={"id":sid,"entityId":entity,"displayId":display,"title":display,"date":date,"dataset":public,
                        "datasets":[public],"cloud":cloud,"foot":mapping(foot),"coverage":min(100,coverage),
                        "score":round(100*(.8*min(1,coverage/100)+.2*(1-cloud/100))) if cloud is not None else round(min(100,coverage)),
                        "suggested":False,"options":choices,"availableOptions":[],"candidateOptions":choices if can_download else [],
                        "downloadable":False,"selectable":bool(can_download),"locationVerified":True,"dateVerified":True,
                        "footprintSource":"USGS acquisition metadata","processingLevel":metadata_level,"spatialResolution":30,
                        "spectralChannels":198,"catalogBandRecordCount":None}
        return not all_intersecting and len(found)>=wanted

    acquisition={"start":start,"end":end}
    filters=[("geojson",{"filterType":"geojson","geoJson":geom}),
             ("mbr",{"filterType":"mbr","lowerLeft":{"longitude":west,"latitude":south},"upperRight":{"longitude":east,"latitude":north}}),
             ("date_only",None),("unfiltered_catalog",None)]
    clean_response=False
    for route, spatial in filters:
        if stop(): break
        if route=="unfiltered_catalog" and record_ids: break
        scene_filter={} if route=="unfiltered_catalog" else {"acquisitionFilter":acquisition}
        if spatial: scene_filter["spatialFilter"]=spatial
        emit("catalog_search",message="Searching public Hyperion acquisitions",route=route)
        def progress(p):
            emit("catalog_pagination",**{k:v for k,v in p.items() if k!="stage"},verifiedScenes=len(found),route=route)
        try:
            # Callback consumes pages also in all-intersecting mode. This is a
            # local geometry filter, never a fabricated match from catalog count.
            _, info=_scene_search_pages(req,public,{"datasetName":public,"sceneFilter":scene_filter,"metadataType":"full"},
                    page_size=1000,max_records=scan_cap,stop_cb=stop,progress_cb=progress,
                    enough_cb=lambda batch:process_page(batch,route))
            diag["attempts"].append({"route":route,**info})
            clean_response=True
            diag["truncated"]=bool(info["truncated"])
            diag["stoppedAtRequestedSceneTarget"]=bool(info["stoppedAtRequestedSceneTarget"])
            diag["cancelled"]=bool(info["cancelled"])
            if found or stop(): break
        except InterruptedError:
            diag["cancelled"]=True;break
        except Exception as exc:
            diag["attempts"].append({"route":route,"error":str(exc)[:350]})
            diag["truncated"]=True
            if found: break
    diag["footprintVerification"]["excludedUnverified"]=len(unknown)
    diag["rejectedOutsideAOI"]=len(rejected)
    diag["rejectedOutsideDateRange"]=len(wrong_dates)
    diag["recordsCollected"]=len(record_ids)
    diag["cancelled"]=bool(diag["cancelled"] or stop())
    diag["timingsSeconds"]={"total":round(time.perf_counter()-stamp,3)}
    diag["eligibleAcquisitionsBeforeLimit"]=len(found)
    diag["truncated"]=bool(diag["truncated"] or unknown or diag["cancelled"] or len(found)>wanted and not all_intersecting)
    if not found and not diag["cancelled"] and (not clean_response or not record_ids or unknown):
        error="USGS public Hyperion catalog did not provide geographically verifiable acquisitions. No cloud-band global scan was performed. "
        errors=[a["error"] for a in diag["attempts"] if a.get("error")]
        raise HyperionSearchError(error+("; ".join(errors)[:350] if errors else "Check the diagnostic report for catalog responses."),diag)
    rows=sorted(found.values(),key=lambda x:(x["coverage"],x["date"]),reverse=True)
    if not all_intersecting: rows=rows[:wanted]
    if rows and can_download: rows[0]["suggested"]=True
    emit("complete",sceneCount=len(rows))
    return {"provider":"USGS M2M","dataset":public,"datasets":[public],"count":len(rows),"rows":rows,
            "searchStatus":"cancelled" if diag["cancelled"] else "complete","downloadPermission":can_download,
            "datasetMatches":len(matches),"datasetAliases":aliases,"permissions":permissions,
            "diagnostics":diag,"optionsError":permission_error}


def _safe_download_url(url):
    parsed = urlparse(str(url or ""))
    if parsed.scheme != "https" or parsed.username or parsed.password or not parsed.hostname or not (parsed.hostname in ("usgs.gov","amazonaws.com") or parsed.hostname.endswith((".usgs.gov",".amazonaws.com"))):
        raise ValueError("USGS returned a non-HTTPS download URL; download was blocked")
    return parsed


def _filename_from_response(response, fallback):
    disposition = response.headers.get("Content-Disposition", "")
    match = re.search(r"filename\*=UTF-8''([^;]+)|filename=\"?([^\";]+)", disposition, re.I)
    name = unquote(match.group(1) or match.group(2)) if match else unquote(urlparse(response.url).path.rsplit("/", 1)[-1])
    name = re.sub(r"[^A-Za-z0-9._() -]+", "_", name).strip(" .")
    if not name or name.lower() in ("download", "file"):
        name = fallback
    if not Path(name).suffix:
        name += ".zip"
    return name[:180]


def _validate_download_file(path, name=None, require_science_data=False):
    path = Path(path)
    display_name = str(name or path.name).casefold()
    suffix = Path(display_name).suffix.casefold()
    with path.open("rb") as stream:
        signature = stream.read(8)
    if suffix == ".zip":
        with zipfile.ZipFile(path) as archive:
            infos=archive.infolist()
            if len(infos)>10000 or sum(i.file_size for i in infos)>100*1024**3:raise ValueError("Archive expansion safety limit exceeded")
            bad = archive.testzip()
            if bad: raise ValueError("ZIP integrity check failed: " + bad)
            members=[n for n in archive.namelist() if not n.endswith("/")]
            if not members: raise ValueError("Downloaded Hyperion ZIP is empty")
            science_members=[n for n in members if Path(n).suffix.casefold() in (".hdf", ".h4", ".h5", ".hdf5", ".tif", ".tiff", ".tar", ".tgz", ".gz", ".zip")]
            if require_science_data and not science_members:
                raise ValueError("USGS product archive contains no Hyperion HDF or GeoTIFF science data")
            for member in members:
                ext=Path(member).suffix.casefold()
                if ext in (".hdf", ".h4", ".h5", ".hdf5"):
                    with archive.open(member) as src: sig=src.read(8)
                    if not (sig.startswith(b"\x0e\x03\x13\x01") or sig == b"\x89HDF\r\n\x1a\n"):
                        raise ValueError("HDF signature validation failed inside ZIP: " + Path(member).name)
                elif ext in (".tif", ".tiff"):
                    with archive.open(member) as src: sig=src.read(8)
                    if sig[:4] not in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
                        raise ValueError("TIFF signature validation failed inside ZIP: " + Path(member).name)
    elif suffix in (".hdf", ".h4", ".h5", ".hdf5"):
        if not (signature.startswith(b"\x0e\x03\x13\x01") or signature == b"\x89HDF\r\n\x1a\n"):
            raise ValueError("Downloaded HDF product has an invalid HDF4/HDF5 signature")
    elif suffix in (".tif", ".tiff"):
        if signature[:4] not in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
            raise ValueError("Downloaded GeoTIFF has an invalid TIFF signature")
    elif display_name.endswith((".tar.gz", ".tgz")) or suffix == ".tar":
        mode = "r:gz" if display_name.endswith((".tar.gz", ".tgz")) else "r:"
        with tarfile.open(path, mode) as archive:
            members=[m for m in archive.getmembers() if m.isfile()]
            if not members: raise ValueError("Downloaded Hyperion TAR archive is empty")
            science=[m for m in members if Path(m.name).suffix.casefold() in (".hdf", ".h4", ".h5", ".hdf5", ".tif", ".tiff")]
            if require_science_data and not science:
                raise ValueError("USGS TAR product contains no Hyperion HDF or GeoTIFF science data")
    elif require_science_data and suffix not in (".hdf", ".h4", ".h5", ".hdf5", ".tif", ".tiff"):
        raise ValueError("Downloaded Hyperion product is not a supported HDF/GeoTIFF science file")
    return True

def _download_response(url, headers):
    from contextlib import contextmanager
    @contextmanager
    def open_response():
        current=url
        for _ in range(8):
            _safe_download_url(current)
            with requests.get(current,headers=headers,stream=True,timeout=DOWNLOAD_TIMEOUT,allow_redirects=False) as response:
                _safe_download_url(response.url)
                if response.status_code in (301,302,303,307,308):
                    current=urljoin(current,response.headers.get("Location",""));continue
                yield response;return
        raise ValueError("Too many USGS download redirects")
    return open_response()

def _stream_download(item, folder, stop_cb, progress_cb, retries=3):
    url=item.get("url");_safe_download_url(url)
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    fallback=str(item.get("entityId") or "Hyperion_scene")+"_"+str(item.get("productName") or "product").replace(" ","_")+".zip"
    product_key=str(item.get("productId") or item.get("downloadId") or item.get("productName") or "product")
    stable_key=str(item.get("entityId") or "scene")+":"+product_key
    manifest_path=folder/".geosat_hyperion_download_names.json";names=load_json(manifest_path)
    expected=int(item.get("expectedSizeBytes") or 0)
    science=bool(re.search(r"l1r|l1gst|l1t",str(item.get("productName") or ""),re.I))
    def safe_name(n):
        n=re.sub(r"[^A-Za-z0-9._() -]+","_",str(n)).strip(" .")[:180] or "product.zip"
        if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])",Path(n).stem):n="_"+n
        return n
    def choose_name(n):
        n=safe_name(n)
        if any(k!=stable_key and str(v).casefold()==n.casefold() for k,v in names.items()):
            q=Path(n);n=q.stem+"_"+hashlib.sha256(stable_key.encode()).hexdigest()[:12]+q.suffix
        return n
    candidate=names.get(stable_key) or item.get("fileName") or item.get("filename") or (unquote(urlparse(url).path.rsplit("/",1)[-1]) if Path(urlparse(url).path).suffix else fallback)
    final=folder/choose_name(candidate)
    def paths(f):return f.with_name(f.name+".part"),f.with_name(f.name+".part.json"),f.with_name(f.name+".verified.json")
    part,meta,verified=paths(final)
    names[stable_key]=final.name;atomic_json(manifest_path,names)
    def reset():part.unlink(missing_ok=True);meta.unlink(missing_ok=True)
    def reuse():
        if not final.is_file():return None
        try:
            old=load_json(verified);size=final.stat().st_size
            # Legacy files without a verification record may be reused only
            # if the catalog gives an exact matching size AND the format is valid.
            if old:
                if old.get("identity")!=stable_key or old.get("size")!=size or old.get("catalogSize")!=expected:raise ValueError("Product identity/size mismatch")
                digest=file_hash(final)
                if digest!=old.get("sha256"):raise ValueError("Existing product checksum mismatch")
            else:
                if not expected or size!=expected:raise ValueError("Existing product size/identity unverified")
                digest=file_hash(final)
            _validate_download_file(final,require_science_data=science)
            atomic_json(verified,{"identity":stable_key,"size":size,"sha256":digest,"catalogSize":expected})
            return {"filename":final.name,"size":size,"sha256":digest,"status":"already_downloaded_and_verified","path":str(final)}
        except Exception:
            # Keep an existing user file until replacement succeeds.
            return None
    cached=reuse()
    if cached:return cached
    last_error=None
    for attempt in range(1,retries+1):
        if stop_cb():raise InterruptedError("Hyperion download stopped")
        info=load_json(meta)
        offset=part.stat().st_size if part.exists() else 0
        tag=strong_etag({"ETag":info.get("etag")})
        if offset and (info.get("identity")!=stable_key or not tag or info.get("catalogSize")!=expected or not isinstance(info.get("total"),int) or offset>=info["total"]):
            reset();offset=0
        headers={"User-Agent":"GeoSat/1.0.13 Hyperion downloader","Accept":"application/octet-stream","Accept-Encoding":"identity"}
        if offset:headers.update(Range=f"bytes={offset}-",**{"If-Range":tag})
        try:
            with _download_response(url,headers) as response:
                response.raise_for_status()
                if response.headers.get("Content-Encoding","identity").lower() not in ("","identity"):reset();raise ValueError("Unexpected HTTP content encoding")
                ct=response.headers.get("Content-Type","").lower()
                if "text/html" in ct or "application/json" in ct:raise ValueError("USGS returned a sign-in or error page instead of a data product")
                if not item.get("fileName") and not item.get("filename"):
                    name=choose_name(_filename_from_response(response,fallback))
                    if name!=final.name:
                        if offset:reset();raise IOError("USGS response filename changed; retrying from start")
                        final=folder/name;part,meta,verified=paths(final)
                        reset();names[stable_key]=name;atomic_json(manifest_path,names)
                length=response.headers.get("Content-Length")
                if length is not None and not str(length).isdigit():reset();raise IOError("Invalid Content-Length")
                length=int(length) if length is not None else None
                newtag=strong_etag(response.headers)
                if response.status_code==206:
                    m=re.fullmatch(r"bytes\s+(\d+)-(\d+)/(\d+)",response.headers.get("Content-Range",""),re.I)
                    if not offset or not m or int(m[1])!=offset or int(m[2])!=int(m[3])-1 or int(m[3])!=info.get("total") or newtag!=tag or (length is not None and length!=int(m[3])-offset):
                        reset();raise IOError("Invalid or changed USGS HTTP Range response")
                    total=int(m[3])
                elif response.status_code==200:
                    reset();offset=0;total=length if length is not None else expected
                else:reset();raise IOError("Unexpected USGS HTTP response status")
                require_space(folder,max(0,total-offset) if total else 0)
                atomic_json(meta,{"identity":stable_key,"etag":newtag,"total":total,"catalogSize":expected})
                done=offset
                with part.open("ab" if offset else "wb") as output:
                    for chunk in response.iter_content(1024*1024):
                        if stop_cb():raise InterruptedError("Hyperion download stopped")
                        if not chunk:continue
                        require_space(folder,len(chunk));output.write(chunk);done+=len(chunk)
                        if total and done>total:raise IOError("USGS returned excess bytes")
                        progress_cb({"current_file":final.name,"file_bytes":done,"file_total_bytes":total})
                    output.flush();os.fsync(output.fileno())
                if total and done!=total:raise IOError(f"Incomplete Hyperion download: {done} of {total} bytes")
            try:
                if part.stat().st_size<8:raise ValueError("Downloaded Hyperion product too small")
                _validate_download_file(part,final.name,require_science_data=science)
            except Exception:reset();raise
            digest=file_hash(part);size=part.stat().st_size
            part.replace(final)
            atomic_json(verified,{"identity":stable_key,"size":size,"sha256":digest,"catalogSize":expected})
            meta.unlink(missing_ok=True)
            return {"filename":final.name,"size":size,"sha256":digest,"status":"downloaded_and_verified","path":str(final)}
        except InterruptedError:raise
        except Exception as exc:
            last_error=exc
            if getattr(getattr(exc,"response",None),"status_code",None)==416:reset()
            if attempt<retries:
                retry_after=getattr(getattr(exc,"response",None),"headers",{}).get("Retry-After")
                try:delay=max(1,min(30,float(retry_after))) if retry_after else min(2**attempt,12)
                except (ValueError,TypeError):delay=min(2**attempt,12)
                for _ in range(int(delay*4)):
                    if stop_cb():raise InterruptedError("Hyperion download stopped")
                    time.sleep(.25)
    raise RuntimeError(str(last_error)[:350])


def _safe_extract_member_name(name):
    rel = PurePosixPath(str(name).replace("\\", "/"))
    if rel.is_absolute() or not rel.parts or any(part in ("", ".", "..") for part in rel.parts):
        return None
    if re.match(r"^[A-Za-z]:", str(name)) or any(
        not part.strip(" .") or part!=part.rstrip(" .") or re.search(r'[:<>|?*"]',part)
        or re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])",Path(part).stem)
        for part in rel.parts):
        return None
    return rel


def _extract_product_archive(archive_path, output_dir):
    """Extract only raster and sidecar files; reject traversal and archive links."""
    archive_path = Path(archive_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    allowed = {".tif", ".tiff", ".hdf", ".h4", ".h5", ".hdf5", ".hdr", ".txt", ".xml", ".met", ".json", ".csv", ".tar", ".tgz", ".gz", ".zip"}
    extracted = [];seen=set()
    def target_for(rel):
        target=output_dir.joinpath(*rel.parts)
        key=str(rel).casefold()
        if key in seen:raise ValueError("Duplicate archive member path")
        seen.add(key)
        if not target.resolve().is_relative_to(output_dir.resolve()) or target.is_symlink():
            raise ValueError("Unsafe archive destination")
        return target
    def copy_member(src,target,size):
        require_space(target.parent,size)
        import tempfile
        fd,tmp=tempfile.mkstemp(prefix=".extract-",suffix=".tmp",dir=target.parent)
        try:
            with os.fdopen(fd,"wb") as dst:shutil.copyfileobj(src,dst,1024*1024)
            if Path(tmp).stat().st_size!=size:raise IOError("Archive member size mismatch")
            if target.exists() and file_hash(target)==file_hash(tmp):return
            os.replace(tmp,target)
        finally:Path(tmp).unlink(missing_ok=True)
    def budget(count,size):
        if count>10000 or size>100*1024**3:raise ValueError("Archive expansion safety limit exceeded")
        require_space(output_dir,size)
    if archive_path.suffix.casefold() == ".zip":
        with zipfile.ZipFile(archive_path) as archive:
            entries=archive.infolist();budget(len(entries),sum(i.file_size for i in entries))
            for info in entries:
                if info.is_dir():
                    continue
                rel = _safe_extract_member_name(info.filename)
                if rel is None or Path(rel.name).suffix.casefold() not in allowed:
                    continue
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    continue
                target = target_for(rel)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as src:copy_member(src,target,info.file_size)
                extracted.append(target)
    elif archive_path.name.casefold().endswith((".tar", ".tar.gz", ".tgz")):
        mode = "r:gz" if archive_path.name.casefold().endswith((".tar.gz", ".tgz")) else "r:"
        with tarfile.open(archive_path, mode) as archive:
            entries=archive.getmembers();budget(len(entries),sum(i.size for i in entries if i.isfile()))
            for member in entries:
                if not member.isfile():
                    continue
                rel = _safe_extract_member_name(member.name)
                if rel is None or Path(rel.name).suffix.casefold() not in allowed:
                    continue
                src = archive.extractfile(member)
                if src is None:
                    continue
                target = target_for(rel)
                target.parent.mkdir(parents=True, exist_ok=True)
                with src:copy_member(src,target,member.size)
                extracted.append(target)
    else:
        extracted.append(archive_path)
    return extracted


def _envi_wavelengths_for(path):
    path = Path(path)
    candidates = [path.with_suffix(".hdr")]
    candidates += list(path.parent.glob("*.hdr"))[:4]
    for hdr in candidates:
        if not hdr.is_file():
            continue
        try:
            text = hdr.read_text(encoding="utf-8", errors="ignore")
            match = re.search(r"(?is)wavelength\s*=\s*\{([^}]+)\}", text)
            if not match:
                continue
            values = [float(v.strip()) for v in re.split(r"[,\s]+", match.group(1).strip()) if v.strip()]
            units = re.search(r"(?im)wavelength\s+units\s*=\s*([^\r\n]+)", text)
            unit = units.group(1).strip().casefold() if units else ""
            if "mic" in unit or "um" in unit:
                values = [v * 1000.0 for v in values]
            return values
        except Exception:
            continue
    return []


def _hyperion_band_numbers(count):
    if count == 242:
        return list(range(1, 243))
    if count == 198:
        # Some derivatives omit the uncalibrated channels and retain only
        # the two calibrated focal-plane ranges, in their native order.
        return list(range(8, 58)) + list(range(77, 225))
    return []


def _write_single_band_tiff(src, band_index, target):
    import rasterio
    import numpy as np
    profile = src.profile.copy()
    profile.update(driver="GTiff", count=1, compress="deflate", BIGTIFF="IF_SAFER")
    profile.pop("photometric", None)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    import tempfile
    require_space(target.parent,src.width*src.height*np.dtype(src.dtypes[band_index-1]).itemsize)
    fd,name=tempfile.mkstemp(prefix=".band-",suffix=".tif",dir=target.parent);os.close(fd)
    tmp=Path(name)
    try:
        with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True):
            with rasterio.open(tmp,"w",**profile) as dst:
                for _,window in dst.block_windows(1):
                    data=src.read(band_index,window=window);dst.write(np.asarray(data),1,window=window)
                    dst.write_mask(src.read_masks(band_index,window=window),window=window)
                try:dst.scales=(src.scales[band_index-1],);dst.offsets=(src.offsets[band_index-1],)
                except Exception:pass
                try:dst.update_tags(**src.tags())
                except Exception:pass
                try:dst.update_tags(1,**src.tags(band_index))
                except Exception:pass
                try:
                    desc=src.descriptions[band_index-1]
                    if desc:dst.set_band_description(1,str(desc))
                except Exception:pass
        with rasterio.open(tmp) as check:check.read(1,window=rasterio.windows.Window(0,0,1,1))
        os.replace(tmp,target)
    finally:tmp.unlink(missing_ok=True)
    return target


def _process_hyperion_product(file_result, scene_id, destination, options=None):
    """Preserve the downloaded archive and create named per-band GeoTIFFs when possible."""
    import csv
    import rasterio
    from spectral_quality import (
        hyperion_band_type, hyperion_filename, parse_hyperion_band_number,
        classify_hyperion_band, inspect_raster_band, write_quality_report,
    )
    options = options or {}
    archive_path = Path(file_result["path"])
    scene_folder = Path(destination) / re.sub(r"[^A-Za-z0-9._-]+", "_", str(scene_id)).strip("._")
    product_key = re.sub(r"[^A-Za-z0-9._-]+", "_", archive_path.stem).strip("._") or "product"
    extract_folder = scene_folder / "Extracted" / product_key
    band_folder = scene_folder / "Bands"
    warnings = []
    extracted = _extract_product_archive(archive_path, extract_folder)
    nested_archives = [p for p in extracted if p.suffix.casefold() in (".tar", ".tgz", ".gz", ".zip") or p.name.casefold().endswith(".tar.gz")]
    for nested in nested_archives:
        nested_dir = extract_folder / (nested.name.replace(".tar.gz", "").replace(".tgz", "").replace(".tar", "").replace(".zip", "") + "_contents")
        try:
            extracted.extend(_extract_product_archive(nested, nested_dir))
        except Exception as exc:
            warnings.append(f"{nested.name}: nested archive extraction failed ({type(exc).__name__}).")
    tif_paths = [p for p in extracted if p.suffix.casefold() in (".tif", ".tiff")]
    hdf_paths = [p for p in extracted if p.suffix.casefold() in (".hdf", ".h4", ".h5", ".hdf5")]
    raster_paths = tif_paths + hdf_paths
    band_files = []
    verified_band_numbers = set()
    quality_records = []
    quality_enabled = bool(options.get("qualityScreening", False))
    quality_level = str(options.get("qualityLevel") or "basic").casefold()
    if quality_level not in ("basic", "standard", "advanced"):
        quality_level = "basic"
    add_band = bool(options.get("bandNumberPrefix", True))
    add_type = bool(options.get("spectralTypePrefix", True))
    add_quality = bool(options.get("qualityFilenameStatus", False))
    for source_path in raster_paths:
        try:
            with rasterio.open(source_path) as ds:
                subdatasets = list(getattr(ds, "subdatasets", []) or [])
                if subdatasets:
                    sub_numbers = _hyperion_band_numbers(len(subdatasets))
                    if not sub_numbers:
                        warnings.append(f"{source_path.name}: HDF exposes {len(subdatasets)} subdatasets; physical Hyperion band mapping is not verified.")
                        if quality_enabled:
                            quality_records.append({"scene_id": scene_id, "band_number": "", "spectral_type": "UNKNOWN",
                                "calibration_status": "UNKNOWN", "quality_status": "UNVERIFIED", "filename": source_path.name,
                                "notes": f"HDF subdataset count {len(subdatasets)} does not match the known 198/242-channel layouts."})
                        continue
                    for index, (sub_path, band_number) in enumerate(zip(subdatasets, sub_numbers), 1):
                        with rasterio.open(sub_path) as subds:
                            wavelengths = _envi_wavelengths_for(source_path)
                            wavelength = wavelengths[index - 1] if index <= len(wavelengths) else None
                            spectral_type = hyperion_band_type(band_number, wavelength)
                            record = inspect_raster_band(subds, 1, band_number, quality_level, wavelength) if quality_enabled else classify_hyperion_band(band_number, wavelength, None)
                            name = hyperion_filename(source_path.name, band_number, spectral_type, record.get("quality_status"), add_band, add_type, add_quality)
                            target = band_folder / name
                            if target.exists(): target = band_folder / (target.stem + f"_index{index:03d}" + target.suffix)
                            _write_single_band_tiff(subds, 1, target)
                            record.update(scene_id=scene_id, filename=target.name)
                            band_files.append(str(target))
                            verified_band_numbers.add(int(band_number))
                            if quality_enabled: quality_records.append(record)
                    continue
                if ds.count > 1:
                    band_numbers = _hyperion_band_numbers(int(ds.count))
                    if not band_numbers:
                        warnings.append(f"{source_path.name}: {ds.count} bands; original kept, band-number mapping not verified.")
                        if quality_enabled:
                            quality_records.append({
                                "scene_id": scene_id, "band_number": "", "spectral_type": "UNKNOWN",
                                "calibration_status": "UNKNOWN", "quality_status": "UNVERIFIED",
                                "filename": source_path.name, "notes": f"Cannot map {ds.count} raster bands to EO-1 Hyperion physical channel numbers.",
                            })
                        continue
                    wavelengths = _envi_wavelengths_for(source_path)
                    for index, band_number in enumerate(band_numbers, 1):
                        wavelength = wavelengths[index - 1] if index <= len(wavelengths) else None
                        spectral_type = hyperion_band_type(band_number, wavelength)
                        if quality_enabled:
                            record = inspect_raster_band(ds, index, band_number, quality_level, wavelength)
                        else:
                            record = classify_hyperion_band(band_number, wavelength, None)
                        name = hyperion_filename(source_path.name, band_number, spectral_type,
                                                 record.get("quality_status"), add_band, add_type, add_quality)
                        target = band_folder / name
                        if target.exists():
                            target = band_folder / (target.stem + f"_index{index:03d}" + target.suffix)
                        _write_single_band_tiff(ds, index, target)
                        record.update(scene_id=scene_id, filename=target.name)
                        band_files.append(str(target))
                        verified_band_numbers.add(int(band_number))
                        if quality_enabled:
                            quality_records.append(record)
                elif ds.count == 1:
                    source_scene = _record_scene_id({"displayId":source_path.name})
                    expected_scene = _record_scene_id({"displayId":str(scene_id)})
                    if source_scene and expected_scene and source_scene != expected_scene:
                        warnings.append(f"{source_path.name}: unexpected acquisition, not counted.")
                        continue
                    observed_number = parse_hyperion_band_number(source_path.name) or parse_hyperion_band_number(file_result.get('productName') or '')
                    expected_number = file_result.get('bandNumber')
                    if observed_number is not None and expected_number is not None and int(observed_number) != int(expected_number):
                        warnings.append(f"{source_path.name}: returned band {observed_number} does not match requested band {expected_number}; not counted as verified.")
                        continue
                    band_number = observed_number if observed_number is not None else expected_number
                    if band_number is None:
                        warnings.append(f"{source_path.name}: one-band raster has no recognizable Hyperion band number; original retained.")
                        if quality_enabled:
                            quality_records.append({
                                "scene_id": scene_id, "band_number": "", "spectral_type": "UNKNOWN",
                                "calibration_status": "UNKNOWN", "quality_status": "UNVERIFIED",
                                "filename": source_path.name, "notes": "No physical Hyperion band number could be parsed from the filename.",
                            })
                        continue
                    # Raster headers alone do not prove a readable channel.
                    # Decode all rows in bounded chunks, even when optional quality screening is disabled.
                    from rasterio.windows import Window
                    for y in range(0, ds.height, 1024):
                        ds.read(1, window=Window(0, y, ds.width, min(1024, ds.height-y)))
                    wavelengths = _envi_wavelengths_for(source_path)
                    wavelength = wavelengths[0] if wavelengths else None
                    spectral_type = hyperion_band_type(band_number, wavelength)
                    if quality_enabled:
                        record = inspect_raster_band(ds, 1, band_number, quality_level, wavelength)
                    else:
                        record = classify_hyperion_band(band_number, wavelength, None)
                    name = hyperion_filename(source_path.name, band_number, spectral_type,
                                             record.get("quality_status"), add_band, add_type, add_quality)
                    target = band_folder / name
                    if not target.exists() or file_hash(target)!=file_hash(source_path):
                        target.parent.mkdir(parents=True,exist_ok=True);require_space(target.parent,source_path.stat().st_size)
                        temp=target.with_name(target.name+".copying")
                        try:shutil.copy2(source_path,temp);os.replace(temp,target)
                        finally:temp.unlink(missing_ok=True)
                    record.update(scene_id=scene_id, filename=target.name)
                    if quality_enabled:
                        digest=hashlib.sha256()
                        with source_path.open("rb") as band_stream:
                            for chunk in iter(lambda:band_stream.read(1024*1024),b""): digest.update(chunk)
                        record["file_sha256"]=digest.hexdigest()
                    band_files.append(str(target))
                    verified_band_numbers.add(int(band_number))
                    if quality_enabled:
                        quality_records.append(record)
        except Exception as exc:
            warnings.append(f"{source_path.name}: raster inspection/extraction unavailable ({type(exc).__name__}: {str(exc)[:180]}).")
            if quality_enabled:
                band_number = parse_hyperion_band_number(source_path.name) or parse_hyperion_band_number(file_result.get('productName') or '') or file_result.get('bandNumber')
                if band_number is not None:
                    quality_records.append({
                        "scene_id": scene_id, "band_number": band_number,
                        "spectral_type": hyperion_band_type(band_number),
                        "calibration_status": "CALIBRATED" if 8 <= band_number <= 57 or 77 <= band_number <= 224 else "UNCALIBRATED",
                        "quality_status": "UNVERIFIED", "filename": source_path.name,
                        "notes": f"Could not inspect raster: {type(exc).__name__}: {str(exc)[:180]}",
                    })
                elif source_path.suffix.casefold() in (".hdf", ".h4", ".h5", ".hdf5"):
                    for n in range(1,243):
                        record = classify_hyperion_band(n, None, None)
                        record.update(scene_id=scene_id, filename=source_path.name,
                                      notes=(record.get("notes") or "") + " HDF container could not be opened by the bundled raster reader.")
                        quality_records.append(record)
    # L1R HDF is retained even if the bundled GDAL build cannot expose its subdatasets.
    if not raster_paths:
        warnings.append("No individual Hyperion HDF/GeoTIFF files were found in the downloaded product archive.")
    quality_report = None
    return {
        "band_files": band_files,
        "band_file_count": len(band_files),
        "verified_band_numbers": sorted(verified_band_numbers),
        "quality_records": quality_records,
        "quality_report": quality_report,
        "extracted_files": [str(p) for p in extracted],
        "processing_warnings": warnings,
        "extracted_folder": str(extract_folder),
    }



def _public_product_resolution(request_fn, row, choice, state_cb, stop_cb):
    """Resolve real public scene archives first; only then related file groups.
    Never submit a synthetic VERIFY ID, guessed entity ID, or one band as a full set.
    """
    pref=str(choice["processingLevel"]).upper()
    ref=choice["sceneItems"][0]
    alias=ref["datasetNames"][0]
    eid=str(ref["entityId"])
    logs=[]
    options=[]
    def fetch(dataset, entities, include_groups, route):
        if stop_cb(): raise InterruptedError("Hyperion product verification stopped")
        payload={"datasetName":dataset,"entityIds":entities}
        if include_groups is not None: payload["includeSecondaryFileGroups"]=include_groups
        err=""
        raw=[]
        try:
            raw=request_fn("download-options",payload) or []
            if isinstance(raw,dict): raw=raw.get("downloadOptions") or raw.get("results") or raw.get("data") or []
        except InterruptedError: raise
        except Exception as exc: err=str(exc)[:350]
        normalized=[dict(o,datasetName=dataset) for o in _normalize_options(raw) if o.get("entityId") in entities]
        logs.append({"route":route,"datasetName":dataset,"entitySample":entities[:3],"requestedEntityCount":len(entities),
                     "optionCount":len(normalized),"error":err,
                     "optionSample":[{k:o.get(k) for k in ("id","entityId","productName","available","fileGroups","secondaryDownloadCount")} for o in normalized[:12]]})
        state_cb({"phase":"product_verification","productVerification":{"requestedEntities":len(entities),"batchesTotal":len(logs),
                  "batchesCompleted":len(logs),"batches":list(logs),"scenes":[]}})
        return normalized
    def candidates(opts):
        return [o for o in opts if o.get("spectral") and (pref=="AUTO" or _option_level(o)==pref)]
    def archive_priority(o):
        name=_level_key(o["productName"])
        if not o.get("available") or not (o.get("directAvailable") or o.get("bulkAvailable")): return -1
        # Group or single-band product names must never be mistaken for an archive.
        if any(x in name for x in ("bandcloud","allfiles","filegroup","individualband","bandfiles")) or re.search(r"(?:^|[^a-z0-9])b\d{3}(?:[^0-9]|$)",o["productName"],re.I): return -1
        if not any(x in name for x in ("geotiff","hdf","bundle","archive","product")): return -1
        return {"L1T":3,"L1GST":2,"L1R":1}.get(_option_level(o),0)
    def install(opt, summary):
        row["options"]=[opt];row["selectedProductId"]=opt["id"]
        state_cb({"phase":"product_verification","productVerification":{"requestedEntities":1,"batchesTotal":len(logs),
                  "batchesCompleted":len(logs),"batches":list(logs),"scenes":[{"sceneId":row["id"],
                  "processingLevel":opt["processingLevel"],"expectedCalibratedBandCount":198,**summary}]}})
        return row
    for include_groups in (None,False,True):
        options.extend(fetch(alias,[eid],include_groups,"public_archive" if include_groups is None else "public_related_files" if include_groups else "public_archive_explicit"))
        archives=[o for o in candidates(options) if archive_priority(o)>=0]
        if archives:
            best=max(archives,key=lambda o:(archive_priority(o),o.get("directAvailable"),int(o.get("sizeBytes") or 0)))
            # Direct whole archive; do not expand unrelated secondaries.
            best=dict(best,sceneEntityId=eid,processingLevel=_option_level(best),pendingVerification=False,
                      secondaryDownloads=[],bandItems=[],wholeArchive=True)
            return install(best,{"archiveProductId":best["id"],"archiveContentsUnverified":True})
    for opt in sorted(candidates(options),key=lambda o:{"L1T":0,"L1GST":1,"L1R":2}.get(_option_level(o),3)):
        level=_option_level(opt)
        if not level: continue
        groups=[]
        raw_groups=opt.get("fileGroups") or []
        if isinstance(raw_groups,(str,dict)): raw_groups=[raw_groups]
        for item in raw_groups:
            gid=item if isinstance(item,str) else (item.get("fileGroupId") or item.get("id") if isinstance(item,dict) else None)
            if gid and str(gid) not in groups: groups.append(str(gid))
        if groups:
            plan={"datasetName":alias,"entityId":eid,"fileGroups":groups,"productId":opt["id"]}
            live=dict(opt,processingLevel=level,available=True,pendingVerification=False,bandItems=[],fileGroupPlan=plan)
            return install(live,{"fileGroupPlan":plan,"availabilityUnverifiedUntilGroupRequest":True})
        if opt.get("secondaryAvailableCount"):
            # Only accept genuine named calibrated band children from the real response.
            children=[]
            for child in opt.get("secondaryDownloads") or []:
                if not isinstance(child,dict): continue
                name=" ".join(str(child.get(k) or "") for k in ("entityId","displayId","productName","name","filename","fileName"))
                m=re.search(r"(?i)(?:^|[^A-Z0-9])B(\d{3})(?:[^0-9]|$)",name)
                if not m: continue
                n=int(m.group(1))
                if n not in CALIBRATED_BANDS: continue
                if not any(_truthy(child.get(k)) for k in ("available","bulkAvailable","isAvailable","downloadable")): continue
                if child.get("id") is None and child.get("productId") is None: continue
                children.append(dict(child,bandNumber=n,productName=child.get("productName") or child.get("filename") or f"Hyperion {level} B{n:03d}"))
            if children:
                live=dict(opt,sceneEntityId=eid,processingLevel=level,available=True,pendingVerification=False,secondaryDownloads=children)
                # Make the existing transfer worker explicitly expand actual children.
                live["productName"]="Hyperion "+level+" band files"
                return install(live,{"calibratedAvailableBandCount":len({c["bandNumber"] for c in children})})
    # Fallback to actual band records for the selected acquisition only. Never
    # scan the global cloud-band catalog. Require a discovered metadata field.
    cloud_alias="eo1_hyp_cloud_band_files_combined"
    try:
        if stop_cb(): raise InterruptedError("Hyperion product verification stopped")
        fields=request_fn("dataset-filters",{"datasetName":cloud_alias}) or []
        if isinstance(fields,dict): fields=fields.get("filters") or fields.get("results") or []
        field=next((f for f in fields if isinstance(f,dict) and f.get("id") and _meta_key(f.get("fieldLabel") or f.get("fieldName")) in ("filename","entityid")),None)
        if field:
            sid=row["id"]
            payload={"datasetName":cloud_alias,"metadataType":"full","sceneFilter":{
                "acquisitionFilter":{"start":row["date"],"end":row["date"]},
                "metadataFilter":{"filterType":"value","filterId":field["id"],"operand":"like","value":sid+"%"}}}
            records,scan=_scene_search_pages(request_fn,cloud_alias,payload,page_size=500,max_records=1500,stop_cb=stop_cb)
            matching=[r for r in records if _record_scene_id(r)==sid]
            logs.append({"route":"selected_acquisition_cloud_catalog","recordsCollected":len(records),"matchingRecords":len(matching),"truncated":scan["truncated"]})
            # Keep opaque provider entity IDs, parse display names for band numbers.
            level_items={}
            parents=[]
            for r in matching:
                actual=str(r.get("entityId") or "")
                b=_record_band(r)
                if not actual: continue
                if b and b["bandNumber"] in CALIBRATED_BANDS and (pref=="AUTO" or b["processingLevel"]==pref):
                    level_items.setdefault(b["processingLevel"],{})[b["bandNumber"]]={"entityId":actual,"bandNumber":b["bandNumber"],
                            "datasetNames":[cloud_alias],"processingLevel":b["processingLevel"]}
                elif re.search(r"(?:_|\.)FGDC(?:$|[_\.])",str(r.get("displayId") or actual),re.I):
                    parents.append({"entityId":actual,"datasetName":cloud_alias})
            if level_items:
                level, items=max(level_items.items(),key=lambda kv:(len(kv[1]),kv[0]=="L1T",kv[0]=="L1GST"))
                old=dict(choice,id=level,processingLevel=level,publicScenePlan=False,sceneItems=[],bandItems=list(items.values()),parentRefs=parents)
                row["options"]=[old];row["selectedProductId"]=level
                return resolve_selected_products(request_fn,[row],state_cb,stop_cb)[0]
    except InterruptedError: raise
    except Exception as exc:
        logs.append({"route":"selected_acquisition_cloud_catalog","error":str(exc)[:350]})
    summary={"sceneId":row["id"],"processingLevel":pref,"expectedCalibratedBandCount":198,"availabilityUnknown":True}
    state_cb({"phase":"product_verification","productVerification":{"batchesTotal":len(logs),"batchesCompleted":len(logs),"batches":logs,"scenes":[summary]}})
    errors=[b["error"] for b in logs if b.get("error")]
    raise ValueError(row["id"]+" "+pref+": no verified archive or calibrated band download option; availability unknown. "+("; ".join(errors)[:350] if errors else "Review diagnostic report."))


def resolve_selected_products(request_fn, selected, state_cb, stop_cb):
    """Resolve download-options only for the user's chosen scene/level.

    Pending catalog options are never submitted to download-request. Resolve
    real provider entity/product pairs, reject metadata, preserve error counts.
    """
    import copy
    working = copy.deepcopy(selected)
    for index,row in enumerate(working):
        choice=next((o for o in row.get("options",[]) if str(o.get("id"))==str(row.get("selectedProductId"))),None)
        if choice and choice.get("publicScenePlan") and choice.get("pendingVerification"):
            working[index]=_public_product_resolution(request_fn,row,choice,state_cb,stop_cb)
    pending = []
    targets = {}
    for row in working:
        chosen = str(row.get("selectedProductId") or "")
        choice = next((o for o in row.get("options", []) if str(o.get("id")) == chosen), None)
        if choice is None:
            raise ValueError("Selected Hyperion processing level is no longer available in the current catalog results")
        if not choice.get("pendingVerification"):
            if _is_metadata_record({"entityId": row.get("id") or row.get("entityId")}, ""):
                raise ValueError("Ancillary metadata is not a Hyperion band set; search again")
            continue
        if _is_metadata_record({"entityId": row.get("id") or row.get("entityId")}, ""):
            raise ValueError("Ancillary metadata is not a Hyperion band set; search again")
        pending.append((row, choice))
        for item in (choice.get("bandItems") or []) + (choice.get("sceneItems") or []):
            eid = str(item.get("entityId") or "")
            if not eid:
                continue
            for alias in item.get("datasetNames") or []:
                targets.setdefault(str(alias), set()).add(eid)
    if not pending:
        return working
    if not targets:
        raise ValueError("No catalog entities to verify for the selected Hyperion band set")

    options_by_entity = {}
    batches_log = []
    lock = threading.Lock()
    target_count = sum(map(len, targets.values()))
    state_cb({"phase": "product_verification", "message": "Checking USGS download options for selected scenes",
              "productVerification": {"requestedEntities": target_count, "batchesTotal": 0,
               "batchesCompleted": 0, "scenes": [], "batches": []}})
    def fetch(alias, entities, secondary=None, route="band"):
        if stop_cb():
            raise InterruptedError("Hyperion product verification stopped")
        payload = {"datasetName": alias, "entityIds": entities}
        if secondary is not None:
            payload["includeSecondaryFileGroups"] = secondary
        err = ""
        normalized = []
        try:
            raw = request_fn("download-options", payload) or []
            if isinstance(raw, dict):
                raw = raw.get("downloadOptions") or raw.get("results") or raw.get("data") or []
            normalized = _normalize_options(raw)
        except InterruptedError:
            raise
        except Exception as exc:
            err = str(exc)[:360]
        returned = set()
        for opt in normalized:
            entity = str(opt.get("entityId") or "")
            if entity not in entities:
                continue
            opt["datasetName"] = alias
            options_by_entity.setdefault((alias, entity), []).append(opt)
            returned.add(entity)
        missing = [e for e in entities if e not in returned]
        batches_log.append({"datasetName": alias, "route": route, "includeSecondaryFileGroups": secondary,
                            "requestedEntityCount": len(entities), "entitySample": entities[:3],
                            "returnedEntityCount": len(returned), "optionCount": len(normalized),
                            "missingEntityCount": len(missing), "error": err,
                            "optionSample": [{k:o.get(k) for k in ("entityId","id","productName","available","fileGroups","secondaryDownloadCount")} for o in normalized[:3]]})
        state_cb({"phase": "product_verification", "productVerification": {
            "requestedEntities": target_count, "batchesTotal": len(batches_log),
            "batchesCompleted": len(batches_log), "scenes": [], "batches": list(batches_log)}})
        return missing, bool(err)

    for alias, values in targets.items():
        ids = sorted(values, key=lambda eid: (not bool((parsed := _parse_band_entity_id(eid)) and parsed["bandNumber"] in CALIBRATED_BANDS), eid))
        # Start with a single calibrated entity, no optional file-group field.
        # Only continue when the endpoint accepts that request. No parallel bursts.
        probe = ids[:1]
        missing, error = fetch(alias, probe)
        if missing:
            missing, error = fetch(alias, probe, False, "single_probe")
        if missing:
            missing, error = fetch(alias, probe, True, "single_probe")
        if missing:
            # Try a different entity before concluding the endpoint is failing.
            other = ids[1:2]
            if other:
                missing, error = fetch(alias, other, None, "second_probe")
            if missing or not other:
                continue
        remaining = [eid for eid in ids if (alias,eid) not in options_by_entity]
        for offset in range(0, len(remaining), 25):
            batch = remaining[offset:offset+25]
            missing, error = fetch(alias, batch)
            if missing and error:
                # Bounded fallback: 5 and then singleton; abort a persistently
                # failing batch rather than issue hundreds of doomed requests.
                for start_at in range(0, len(missing), 5):
                    small = missing[start_at:start_at+5]
                    still, failed = fetch(alias, small, False, "small_batch")
                    if still and failed:
                        singleton_missing, failed = fetch(alias, still[:1], None, "single_retry")
                        if failed and singleton_missing:
                            break
                        for eid in still[1:]:
                            fetch(alias, [eid], None, "single_retry")
            elif missing:
                for eid in missing:
                    fetch(alias, [eid], False, "missing_entity")

    # A cloud band record can be searchable but not a valid primary product
    # for download-options. Ask actual acquisition FGDC parent records for
    # returned group IDs; the parent is never downloaded as a science raster.
    for row, choice in pending:
        level = str(choice.get("processingLevel") or "AUTO").upper()
        direct = {int(i["bandNumber"]) for i in choice.get("bandItems") or []
                  if any((opt := _select_band_option(options_by_entity.get((alias,str(i["entityId"])),[]),level)) and opt.get("available")
                         for alias in i.get("datasetNames") or [])}
        if CALIBRATED_BANDS <= direct:
            continue
        for ref in choice.get("parentRefs") or []:
            alias, eid = str(ref.get("datasetName") or ""), str(ref.get("entityId") or "")
            if not alias or not eid or _record_scene_id({"entityId":eid}) != row.get("id"):
                continue
            fetch(alias, [eid], True, "parent_file_groups")
            for opt in options_by_entity.get((alias,eid),[]):
                if not opt.get("available") or _option_level(opt) != level:
                    continue
                groups = []
                for item in ([opt["fileGroups"]] if isinstance(opt.get("fileGroups"),str) else opt.get("fileGroups") or []):
                    gid = item if isinstance(item,str) else (item.get("fileGroupId") or item.get("id") if isinstance(item,dict) else None)
                    if gid and str(gid) not in groups:
                        groups.append(str(gid))
                if groups:
                    choice["fileGroupPlan"] = {"datasetName": alias, "entityId": eid, "fileGroups": groups,
                                               "productId": opt["id"]}
                    break
            if choice.get("fileGroupPlan"):
                break
    summaries = []
    problems = []
    for row, choice in pending:
        level = str(choice.get("processingLevel") or "AUTO").upper()
        bands = choice.get("bandItems") or []
        catalog = sorted({int(i["bandNumber"]) for i in bands})
        available = set()
        for item in bands:
            options = [opt for alias in item.get("datasetNames") or []
                       for opt in options_by_entity.get((alias, str(item.get("entityId"))), [])]
            chosen = _select_band_option(options, level)
            item["options"] = options
            if chosen and chosen.get("available"):
                item["selectedOption"] = chosen
                item["selectedProductId"] = str(chosen.get("apiId") or chosen.get("id") or "")
                item["downloadable"] = bool(item["selectedProductId"])
                if item["downloadable"]:
                    available.add(int(item["bandNumber"]))
        calibrated = sorted(available & CALIBRATED_BANDS)
        summary = {"sceneId": row.get("id") or row.get("entityId"), "processingLevel": level,
                   "catalogBandCount": len(catalog), "availableBandCount": len(available),
                   "calibratedAvailableBandCount": len(calibrated), "expectedCalibratedBandCount": 198,
                   "missingCalibratedAvailableBands": sorted(CALIBRATED_BANDS - available) if bands else None,
                   "locationVerified": bool(row.get("locationVerified")), "dateVerified": bool(row.get("dateVerified"))}
        if choice.get("fileGroupPlan"):
            choice.update(available=True, pendingVerification=False, bandItems=[],
                          catalogBandCount=len(catalog), calibratedCatalogBandCount=len(set(catalog)&CALIBRATED_BANDS))
            summary["fileGroupPlan"] = choice["fileGroupPlan"]
            summary["availabilityUnverifiedUntilGroupRequest"] = True
        elif bands and calibrated:
            choice.update(available=True, pendingVerification=False, availableBandCount=len(available),
                          availableBandNumbers=sorted(available), calibratedAvailableBandCount=len(calibrated),
                          missingCalibratedAvailableBands=sorted(CALIBRATED_BANDS-available))
        else:
            # A real public acquisition archive is an alternate path, but its
            # calibrated channels must be verified from the downloaded files.
            archive = []
            for item in choice.get("sceneItems") or []:
                for alias in item.get("datasetNames") or []:
                    for opt in options_by_entity.get((alias, str(item.get("entityId"))), []):
                        if opt.get("available") and opt.get("spectral") and (level=="AUTO" or _option_level(opt)==level):
                            archive.append(dict(opt, sceneEntityId=item["entityId"], processingLevel=_option_level(opt)))
            if archive:
                archive.sort(key=lambda x: (bool(x.get("secondaryAvailableCount")), "bundle" in x.get("productName","").casefold(),
                                            int(x.get("sizeBytes") or 0)), reverse=True)
                live = archive[0]
                live["pendingVerification"] = False
                row["options"] = [live]
                row["selectedProductId"] = live["id"]
                summary["archiveProductId"] = live["id"]
                summary["archiveContentsUnverified"] = True
            else:
                summary["availabilityUnknown"] = any(b.get("error") for b in batches_log)
                problems.append(f"{summary['sceneId']} {level}: USGS returned no verified calibrated band download options; "
                                "see single-entity and parent-group probes (availability unknown when API rejects requests)")
        summaries.append(summary)
    state_cb({"phase": "product_verification", "productVerification": {
        "requestedEntities": sum(map(len, targets.values())), "batchesTotal": len(batches_log),
        "batchesCompleted": len(batches_log), "batches": batches_log, "scenes": summaries,
        "errors": problems}})
    if problems:
        raise ValueError("; ".join(problems)[:500])
    return working


def download_worker(request_fn, selected, destination, state_cb, stop_cb, label, processing_options=None):
    """Single-level path is unchanged; ALL uses isolated per-level jobs."""
    if not any(str(r.get("selectedProductId"))=="VERIFY-ALL" for r in selected):
        return _download_worker_single(request_fn,selected,destination,state_cb,stop_cb,label,processing_options)
    import copy
    tasks=[]
    for row in selected:
        if str(row.get("selectedProductId"))!="VERIFY-ALL":tasks.append(row);continue
        for level in ("L1T","L1GST","L1R"):
            chosen=next((o for o in row.get("options",[]) if str(o.get("processingLevel")).upper()==level),None)
            if chosen is None:continue
            r=copy.deepcopy(row);r["selectedProductId"]=chosen["id"];tasks.append(r)
    if not tasks:raise ValueError("No processing levels to verify")
    results=[];outcomes=[];allfiles=[];allbands=[];warnings=[];failed=[];groups=[];checks=[]
    for pos,row in enumerate(tasks,1):
        if stop_cb():raise InterruptedError("Hyperion download stopped")
        chosen=next((o for o in row.get("options",[]) if str(o.get("id"))==str(row["selectedProductId"])),{})
        level=str(chosen.get("processingLevel") or row["selectedProductId"])
        completed=sum(int(r.get("completed_files") or 0) for r in results)
        planned=sum(int(r.get("total_files") or 0) for r in results)
        def update(patch):
            q=dict(patch,levelBatch=pos,levelBatchTotal=len(tasks),currentProcessingLevel=level)
            if "completed_files" in q:q["completed_files"]=completed+int(q["completed_files"] or 0)
            if "total_files" in q:q["total_files"]=planned+int(q["total_files"] or 0)
            if "files" in q:q["files"]=allfiles+list(q["files"])
            if "planned_total_bytes" in q:q["planned_total_bytes"]=sum(int(r.get("downloaded_bytes") or 0) for r in results)+int(q["planned_total_bytes"] or 0)
            q["status"]="downloading";state_cb(q)
        update({"phase":"product_verification","message":f"Verifying product {pos}/{len(tasks)}: {level}","active_files":{}})
        try:
            result=_download_worker_single(request_fn,[row],destination,update,stop_cb,label+"-"+str(pos),processing_options)
        except InterruptedError:raise
        except Exception as exc:
            message=str(exc)[:350]
            outcomes.append({"sceneId":row["id"],"level":level,"status":"unverified","message":message})
            failed.append({"entityId":row["id"],"processingLevel":level,"errorMessage":message});continue
        results.append(result);allfiles.extend(result.get("files",[]));allbands.extend(result.get("band_files",[]))
        warnings.extend(result.get("processing_warnings",[]));failed.extend(result.get("failedDownloads",[]));groups.extend(result.get("groupReports",[]));checks.extend(result.get("quality_records",[]))
        outcomes.append({"sceneId":row["id"],"level":level,"status":result["status"],"message":result.get("message","")})
    status="complete" if all(o["status"]=="complete" for o in outcomes) else "partial" if allfiles else "failed"
    done=sum(int(r.get("completed_files") or 0) for r in results)
    total=sum(int(r.get("total_files") or 0) for r in results)+sum(o["status"]=="unverified" for o in outcomes)
    downloaded=sum(int(r.get("downloaded_bytes") or 0) for r in results)
    expected=sum(int(r.get("expectedCalibratedBandCount") or 0) for r in results)+198*sum(o["status"]=="unverified" for o in outcomes)
    calibrated=sum(int(r.get("downloadedCalibratedBandCount") or 0) for r in results)
    return {"status":status,"progress":round(100*done/max(1,total),1),"message":"All requested product levels verified." if status=="complete" else "Some levels were incomplete or could not be verified; available downloads are preserved.",
            "files":allfiles,"output_folder":str(destination),"completed_files":done,"total_files":total,"requested_files":total,
            "downloaded_bytes":downloaded,"download_total_bytes":downloaded,"band_files":allbands,"band_file_count":len(allbands),
            "quality_records":checks,"processing_warnings":warnings,"failedDownloads":failed,"groupReports":groups,
            "levelOutcomes":outcomes,"levelBatch":len(tasks),"levelBatchTotal":len(tasks),"expectedCalibratedBandCount":expected,
            "downloadedCalibratedBandCount":calibrated,"fileIntegrityVerified":bool(allfiles) and all(bool(f.get("sha256")) for f in allfiles),
            "sceneCompletenessVerified":status=="complete","sceneCompleteness":"COMPLETE" if status=="complete" else "PARTIAL"}

def _download_worker_single(request_fn, selected, destination, state_cb, stop_cb, label, processing_options=None):
    """Download every available band in each selected Hyperion scene/level.

    A checksum validates one file, not scene completeness. This worker therefore
    compares catalog, requested and downloaded band numbers before returning COMPLETE.
    """
    processing_options = processing_options or {}
    selected = resolve_selected_products(request_fn, selected, state_cb, stop_cb)
    downloads = []
    selection_warnings = []
    option_lookup = {}
    option_lookup_by_id = {}
    entity_group_map = {}
    group_expectations = {}
    request_pairs = set()
    group_plans = []
    group_labels = {}

    calibrated_set = set(list(range(8, 58)) + list(range(77, 225)))

    for scene in selected:
        scene_id = str(scene.get("id") or scene.get("entityId") or "")
        product_id = str(scene.get("selectedProductId") or "")
        options = scene.get("options") or []
        option = next((o for o in options if str(o.get("id")) == product_id and o.get("available") and o.get("spectral")), None)
        if not option:
            raise ValueError("Selected Hyperion processing level is no longer available. Search again and choose an available level.")
        group_key = f"{scene_id}_{str(option.get('id') or '').upper()}"
        band_items = option.get("bandItems") or []
        if option.get("fileGroupPlan"):
            plan = dict(option["fileGroupPlan"])
            plan.update(sceneId=scene_id, groupKey=group_key, processingLevel=option["processingLevel"])
            group_plans.append(plan)
            group_expectations[group_key] = {
                "sceneId": scene_id, "processingLevel": option["processingLevel"],
                "catalogBandNumbers": [], "availableBandNumbers": [], "requestedBandNumbers": [],
                "catalogBandCountBeforeGroup": option.get("catalogBandCount"),
                "fileGroupDownload": True,
                "expectedCalibratedBandNumbers": sorted(calibrated_set), "expectedCalibratedBandCount": len(calibrated_set)}
        elif band_items:
            catalog_bands = sorted({int(item.get("bandNumber")) for item in band_items if item.get("bandNumber") is not None})
            available_bands = []
            requested_for_group = []
            for item in band_items:
                entity = str(item.get("entityId") or "")
                band_number = item.get("bandNumber")
                if not entity:
                    continue
                entity_group_map[entity] = {"sceneId": scene_id, "groupKey": group_key,
                                            "bandNumber": int(band_number) if band_number is not None else None}
                selected_option = item.get("selectedOption")
                if not isinstance(selected_option, dict):
                    selected_option = next(
                        (candidate for candidate in item.get("options", [])
                         if str(candidate.get("id")) == str(item.get("selectedProductId") or "")
                         and candidate.get("available") and candidate.get("spectral")),
                        None,
                    )
                product_api_id = (
                    selected_option.get("apiId") or selected_option.get("id")
                    if isinstance(selected_option, dict) else None
                )
                if not product_api_id:
                    continue
                pair = (entity, str(product_api_id))
                if pair in request_pairs:
                    continue
                request_pairs.add(pair)
                product_meta = dict(selected_option)
                product_meta.update({
                    "entityId": entity,
                    "bandNumber": int(band_number) if band_number is not None else None,
                    "sceneGroupId": scene_id,
                    "groupKey": group_key,
                    "productName": str(selected_option.get("productName") or option.get("productName") or "Hyperion band"),
                })
                downloads.append({"entityId": entity, "productId": product_api_id})
                option_lookup[pair] = product_meta
                option_lookup_by_id[str(product_api_id)] = product_meta
                if band_number is not None:
                    available_bands.append(int(band_number))
                    requested_for_group.append(int(band_number))
            group_expectations[group_key] = {
                "sceneId": scene_id,
                "processingLevel": str(option.get("processingLevel") or option.get("id") or ""),
                "catalogBandNumbers": catalog_bands,
                "availableBandNumbers": sorted(set(available_bands)),
                "requestedBandNumbers": sorted(set(requested_for_group)),
                "expectedCalibratedBandNumbers": sorted(calibrated_set),
                "expectedCalibratedBandCount": len(calibrated_set),
            }
            missing_catalog = sorted(calibrated_set - set(catalog_bands))
            missing_available = sorted(calibrated_set - set(available_bands))
            if missing_catalog:
                selection_warnings.append(
                    f"{scene_id} {option.get('id')}: catalog returned {len(catalog_bands)} band records; "
                    f"{len(missing_catalog)} calibrated channels are absent from the catalog."
                )
            elif missing_available:
                selection_warnings.append(
                    f"{scene_id} {option.get('id')}: {len(missing_available)} calibrated channels have no downloadable option."
                )
        else:
            # Scene-level products (for collections that expose a full product
            # rather than one catalog row per band) retain the existing M2M path.
            entity = str(option.get("sceneEntityId") or scene_id)
            secondary = option.get("secondaryDownloads") or []
            available_secondary = []
            if isinstance(secondary, list):
                for child in secondary:
                    if not isinstance(child, dict):
                        continue
                    child_available = (
                        _truthy(child.get("bulkAvailable")) or _truthy(child.get("available")) or
                        _truthy(child.get("isAvailable")) or _truthy(child.get("downloadable"))
                    )
                    child_id = child.get("id") or child.get("productId") or child.get("apiId")
                    if child_available and child_id is not None:
                        available_secondary.append((child, child_id))
            if secondary and len(available_secondary) < len(secondary):
                selection_warnings.append(
                    f"{entity}: USGS marked only {len(available_secondary)} of {len(secondary)} secondary files as available."
                )
            use_secondary = bool(available_secondary) and (
                "band" in str(option.get("productName") or "").casefold() or not _truthy(option.get("bulkAvailable"))
            )
            if use_secondary:
                for child, child_id in available_secondary:
                    child_entity = str(child.get("entityId") or entity)
                    child_name = str(child.get("productName") or child.get("name") or option.get("productName") or "Hyperion band")
                    band_hint = child.get("bandNumber") or child.get("band")
                    if band_hint is not None and not re.search(r"(?i)\bB\d{1,3}\b", child_name):
                        child_name += f" Band {band_hint}"
                    child_meta = dict(option)
                    child_meta.update(child)
                    child_meta.update({
                        "apiId": child_id, "id": str(child_id), "entityId": child_entity,
                        "productName": child_name, "bandNumber": band_hint,
                        "sceneGroupId": scene_id, "groupKey": group_key,
                        "sizeBytes": _option_size(child) or option.get("sizeBytes"),
                    })
                    pair = (child_entity, str(child_id))
                    if pair not in request_pairs:
                        request_pairs.add(pair)
                        downloads.append({"entityId": child_entity, "productId": child_id})
                        option_lookup[pair] = child_meta
                        option_lookup_by_id[str(child_id)] = child_meta
                        entity_group_map[child_entity] = {"sceneId": scene_id, "groupKey": group_key,
                                                          "bandNumber": int(band_hint) if band_hint is not None else None}
            else:
                parent_product_id = option.get("apiId") or product_id
                pair = (entity, str(parent_product_id))
                if pair not in request_pairs:
                    request_pairs.add(pair)
                    downloads.append({"entityId": entity, "productId": parent_product_id})
                    option_meta = dict(option)
                    option_meta.update({"entityId": entity, "sceneGroupId": scene_id, "groupKey": group_key})
                    option_lookup[pair] = option_meta
                    option_lookup_by_id[str(parent_product_id)] = option_meta
                    entity_group_map[entity] = {"sceneId": scene_id, "groupKey": group_key, "bandNumber": None}
            group_expectations[group_key] = {
                "sceneId": scene_id, "processingLevel": str(option.get("processingLevel") or option.get("id") or ""),
                "catalogBandNumbers": [], "availableBandNumbers": [],
                "requestedBandNumbers": [], "expectedCalibratedBandNumbers": sorted(calibrated_set),
                "expectedCalibratedBandCount": len(calibrated_set),
            }

    if not downloads and not group_plans:
        raise ValueError("No downloadable Hyperion band files were available for the selected scene and processing level")
    if stop_cb():
        raise InterruptedError("Hyperion download stopped")

    expected_count = len(downloads) + 198 * len(group_plans)
    state_cb({"phase":"requesting", "total_files":expected_count,
              "message":"Submitting verified Hyperion product IDs to USGS"})
    batch_size = 50
    request_responses = []
    request_batches = []
    labels = []
    duplicate_labels = []
    failed_items = []
    initial_available_count = 0
    initial_preparing_count = 0
    for batch_index, offset in enumerate(range(0, len(downloads), batch_size), 1):
        if stop_cb():
            raise InterruptedError("Hyperion download stopped before request submission")
        batch = downloads[offset:offset + batch_size]
        batch_label = label if len(downloads) <= batch_size else f"{label}-{batch_index:03d}"
        try:
            response = request_fn("download-request", {
                "downloads": batch,
                "label": batch_label,
                "returnAvailable": True,
            }) or {}
            if not isinstance(response, dict):
                response = {}
            request_responses.append((batch_label, response))
            labels.append(batch_label)
            initial_available_count += len(response.get("availableDownloads") or [])
            initial_preparing_count += len(response.get("preparingDownloads") or [])
            duplicates = response.get("duplicateProducts") or {}
            batch_duplicate_labels = (
                list(duplicates.values()) if isinstance(duplicates, dict)
                else list(duplicates) if isinstance(duplicates, list) else []
            )
            for old_label in batch_duplicate_labels:
                if isinstance(old_label, dict):
                    old_label = old_label.get("label") or old_label.get("downloadLabel")
                if old_label and str(old_label) not in labels and str(old_label) not in duplicate_labels:
                    duplicate_labels.append(str(old_label))
            failed_items.extend(x for x in (response.get("failed") or []) if isinstance(x, dict))
            request_batches.append({
                "label": batch_label, "requestedCount": len(batch),
                "availableCount": len(response.get("availableDownloads") or []),
                "preparingCount": len(response.get("preparingDownloads") or []),
                "failedCount": len(response.get("failed") or []),
                "newRecordsCount": len(response.get("newRecords") or []),
                "numInvalidScenes": response.get("numInvalidScenes"),
                "duplicateProductCount": len(batch_duplicate_labels), "error": "",
            })
        except Exception as exc:
            error_text = f"{type(exc).__name__}: {str(exc)[:220]}"
            for item in batch:
                failed_items.append({
                    "entityId": item.get("entityId"), "productId": item.get("productId"),
                    "errorMessage": error_text, "batchLabel": batch_label,
                })
            request_batches.append({
                "label": batch_label, "requestedCount": len(batch),
                "availableCount": 0, "preparingCount": 0,
                "failedCount": len(batch), "newRecordsCount": 0,
                "numInvalidScenes": None, "duplicateProductCount": 0, "error": error_text,
            })

    # Use the documented dataGroups route, not a parent download-request
    # that returns only the first/uncalibrated band. Ephemeral lists are unique.
    import uuid
    for idx, plan in enumerate(group_plans, 1):
        if stop_cb(): raise InterruptedError("Hyperion download stopped")
        list_id = "GeoSat-" + uuid.uuid4().hex
        glabel = f"{label}-group-{idx:03d}"
        try:
            request_fn("scene-list-add", {"listId": list_id, "datasetName": plan["datasetName"],
                                         "entityIds": [plan["entityId"]], "idField": "entityId", "ttl": "PT1H"})
            response = request_fn("download-request", {"label": glabel, "returnAvailable": True,
                "dataGroups": [{"datasetName": plan["datasetName"], "fileGroups": plan["fileGroups"],
                                "listId": list_id, "label": glabel}]}) or {}
            group_labels[glabel] = plan
            request_responses.append((glabel, response))
            labels.append(glabel)
            failed_items.extend(x for x in (response.get("failed") or []) if isinstance(x,dict))
            initial_available_count += len(response.get("availableDownloads") or [])
            initial_preparing_count += len(response.get("preparingDownloads") or [])
            # A duplicate label is accepted only after returned filenames/IDs
            # are validated against this exact scene and processing level.
            duplicates = response.get("duplicateProducts") or {}
            for old in (duplicates.values() if isinstance(duplicates,dict) else duplicates if isinstance(duplicates,list) else []):
                if isinstance(old,dict): old=old.get("label") or old.get("downloadLabel")
                if old and str(old) not in group_labels:
                    group_labels[str(old)] = plan
                    duplicate_labels.append(str(old))
            request_batches.append({"label":glabel,"route":"dataGroups","fileGroups":plan["fileGroups"],
                "requestedCount":198,"availableCount":len(response.get("availableDownloads") or []),
                "preparingCount":len(response.get("preparingDownloads") or []),"failedCount":len(response.get("failed") or []),"error":""})
        except InterruptedError: raise
        except Exception as exc:
            failed_items.append({"entityId":plan["entityId"],"errorMessage":str(exc)[:350]})
            request_batches.append({"label":glabel,"route":"dataGroups","error":str(exc)[:350]})
        finally:
            try: request_fn("scene-list-remove", {"listId":list_id})
            except Exception: pass
    state_cb({"downloadRequestSummary":{"requestedDownloadCount":expected_count,"requestBatches":request_batches,
                                       "fileGroupCount":len(group_plans)}})

    labels.extend(x for x in duplicate_labels if x not in labels)
    resolved = {}
    preparing_ids = set()
    retrieve_poll_count = 0
    retrieve_snapshots = []

    requested_pairs = set(request_pairs)
    products_by_id = {}
    products_by_entity = {}
    for pair, meta in option_lookup.items():
        products_by_id.setdefault(pair[1], []).append(meta)
        products_by_entity.setdefault(pair[0], []).append(meta)
    def match_option(entity, product):
        exact = option_lookup.get((entity, product))
        if exact is not None:
            return exact
        if entity and len(products_by_entity.get(entity, [])) == 1:
            return products_by_entity[entity][0]
        if not entity and product and len(products_by_id.get(product, [])) == 1:
            return products_by_id[product][0]
        return None

    download_identity = {}
    def collect(items, prefix, parent=None, group_plan=None):
        for idx, item in enumerate(items or []):
            if not isinstance(item, dict):
                continue
            normalized = dict(item)
            if isinstance(parent, dict):
                for inherited in ("entityId", "productName", "productId", "bandNumber"):
                    normalized.setdefault(inherited, parent.get(inherited))
            entity = str(normalized.get("entityId") or "")
            product = str(normalized.get("productId") or normalized.get("productCode") or "")
            did_real = str(normalized.get("downloadId") or "")
            if did_real in download_identity:
                prior_entity, prior_product = download_identity[did_real]
                if not entity:
                    entity = prior_entity
                    normalized["entityId"] = entity
                if not product:
                    product = prior_product
                    normalized["productId"] = product
            option_meta = match_option(entity, product)
            if option_meta:
                if not normalized.get("entityId"):
                    normalized["entityId"] = option_meta.get("entityId")
                if not product:
                    normalized["productId"] = option_meta.get("apiId") or option_meta.get("id")
                    product = str(normalized.get("productId") or "")
                normalized.setdefault("bandNumber", option_meta.get("bandNumber"))
                normalized.setdefault("sceneGroupId", option_meta.get("sceneGroupId"))
                normalized.setdefault("groupKey", option_meta.get("groupKey"))
                entity = str(normalized.get("entityId") or entity)
            if group_plan:
                # A group response may keep the parent's entityId. Only accept
                # band identities proven by response IDs, filenames or URL path.
                parsed = next((b for value in (normalized.get("entityId"), normalized.get("displayId"),
                    normalized.get("fileName"), normalized.get("filename"),
                    unquote(urlparse(str(normalized.get("url") or "")).path).rsplit("/",1)[-1])
                    if (b := _parse_band_entity_id(value))), None)
                if parsed and parsed["sceneId"] == group_plan["sceneId"] and parsed["processingLevel"] == group_plan["processingLevel"]:
                    normalized.update(sceneGroupId=group_plan["sceneId"],groupKey=group_plan["groupKey"],bandNumber=parsed["bandNumber"],
                                      entityId=f'{parsed["sceneId"]}_B{parsed["bandNumber"]:03d}_{parsed["processingLevel"]}_TIF',
                                      fileName=f'{parsed["sceneId"]}_B{parsed["bandNumber"]:03d}_{parsed["processingLevel"]}.TIF',
                                      productName="Hyperion "+parsed["processingLevel"])
                    if normalized.get("url") and parsed["bandNumber"] in CALIBRATED_BANDS:
                        resolved[("filegroup",group_plan["groupKey"],parsed["bandNumber"])] = normalized
                elif normalized.get("downloadId") and not normalized.get("url"):
                    preparing_ids.add(str(normalized["downloadId"]))
                for key in ("secondaryDownloads","downloads","files","availableDownloads"):
                    if isinstance(normalized.get(key),list):
                        collect(normalized[key],prefix+"-"+key,normalized,group_plan)
                continue
            pair = (entity, product)
            if did_real and pair in requested_pairs:
                download_identity[did_real] = pair
            if entity and product and requested_pairs and pair not in requested_pairs:
                # Some M2M endpoints omit productId on retrieve; use the entity
                # to keep the response, then match the requested product later.
                if entity not in {x[0] for x in requested_pairs}:
                    continue
            status_text = str(normalized.get("status") or normalized.get("downloadStatus") or "").casefold()
            did = str(normalized.get("downloadId") or f"{prefix}-{idx}-{entity}-{product}")
            if status_text in ("failed", "error", "rejected", "unavailable", "invalid"):
                failed_items.append(normalized)
            elif normalized.get("url"):
                key = pair if entity and product else did
                resolved[key] = normalized
            elif normalized.get("downloadId") and status_text not in (
                "available", "complete", "completed", "ready", "downloaded"
            ):
                preparing_ids.add(str(normalized.get("downloadId")))
            for key in ("secondaryDownloads", "downloads", "files", "availableDownloads"):
                nested = normalized.get(key)
                if isinstance(nested, list):
                    collect(nested, prefix + "-" + key, normalized)

    for batch_label, response in request_responses:
        collect(response.get("availableDownloads"), batch_label + "-initial", group_plan=group_labels.get(batch_label))
        collect(response.get("preparingDownloads"), batch_label + "-initial-preparing", group_plan=group_labels.get(batch_label))
    # Duplicate product requests may point at a previous request label.
    for old_label in duplicate_labels:
        try:
            found = request_fn("download-search", {"label": old_label}) or []
            if isinstance(found, dict):
                found = found.get("results") or found.get("downloads") or found.get("data") or []
            collect(found, "duplicate", group_plan=group_labels.get(old_label))
        except Exception:
            pass

    deadline = time.monotonic() + 900
    last_signature = None
    idle_rounds = 0
    while labels and (len(resolved) < expected_count or preparing_ids):
        if stop_cb():
            raise InterruptedError("Hyperion download stopped while USGS prepared the requested band files")
        if time.monotonic() >= deadline:
            selection_warnings.append("USGS preparation timed out before every requested band file became available.")
            break
        changed = False
        pending_ids_all = set()
        for current_label in labels:
            try:
                retrieve_poll_count += 1
                result = request_fn("download-retrieve", {"label": current_label}) or {}
            except Exception as exc:
                error_text=f"{type(exc).__name__}: {str(exc)[:160]}"
                selection_warnings.append(f"download-retrieve: {error_text}")
                retrieve_snapshots.append({"label":current_label,"error":error_text})
                pending_ids_all.update(preparing_ids)
                continue
            before = len(resolved)
            collect(result.get("available"), current_label + "-available", group_plan=group_labels.get(current_label))
            collect(result.get("requested"), current_label + "-requested", group_plan=group_labels.get(current_label))
            collect(result.get("preparingDownloads"), current_label + "-preparing", group_plan=group_labels.get(current_label))
            failed_now=[x for x in (result.get("failed") or []) if isinstance(x,dict)]
            failed_items.extend(failed_now)
            retrieve_snapshots.append({
                "label":current_label,
                "availableCount":len(result.get("available") or []),
                "requestedCount":len(result.get("requested") or []),
                "preparingCount":len(result.get("preparingDownloads") or []),
                "failedCount":len(failed_now),
            })
            pending_now = result.get("preparingDownloads") or result.get("requested") or []
            pending_now = [
                x for x in pending_now if isinstance(x, dict) and not x.get("url")
                and str(x.get("status") or x.get("downloadStatus") or "").casefold()
                    not in ("failed", "error", "rejected", "unavailable", "invalid",
                        "available", "complete", "completed", "ready", "downloaded")
            ]
            pending_ids = {str(x.get("downloadId")) for x in pending_now if x.get("downloadId")}
            # Accumulate pending IDs across every request label; one ready
            # batch must not hide another batch that is still preparing.
            pending_ids_all.update(pending_ids)
            if len(resolved) > before:
                changed = True
        preparing_ids = pending_ids_all
        signature = (len(resolved), len(preparing_ids), len(failed_items))
        if signature != last_signature:
            changed = True
            last_signature = signature
        if len(resolved) >= expected_count and not preparing_ids:
            break
        if not preparing_ids and len(resolved) < expected_count:
            # If the API has explicitly failed the remainder, do not wait for
            # a false completion. If it has not, allow a few retrieve cycles.
            idle_rounds += 1
            if idle_rounds >= 3:
                break
        else:
            idle_rounds = 0
        if not changed:
            time.sleep(5)

    ready = list(resolved.values())
    state_cb({"downloadRequestSummary":{"requestedDownloadCount":expected_count,"requestBatches":request_batches,
                  "resolvedDownloadCount":len(ready),"retrievePollCount":retrieve_poll_count,"retrieveSnapshots":retrieve_snapshots[-20:],
                  "fileGroupCount":len(group_plans)}, "requestFailed":failed_items[:100]})
    if not ready:
        details = "; ".join(str(x.get("errorMessage") or x.get("message") or x.get("error") or "request failed")[:180]
                            for x in failed_items[:5])
        raise RuntimeError("USGS did not return any ready Hyperion band URLs" + (": " + details if details else ""))

    planned_sizes = []
    for item in ready:
        entity = str(item.get("entityId") or "")
        product = str(item.get("productId") or item.get("productCode") or "")
        option_meta = match_option(entity, product)
        if option_meta:
            item.setdefault("productName", option_meta.get("productName"))
            item.setdefault("bandNumber", option_meta.get("bandNumber"))
            item.setdefault("sceneGroupId", option_meta.get("sceneGroupId"))
            item.setdefault("groupKey", option_meta.get("groupKey"))
            if option_meta.get("sizeBytes"):
                item["expectedSizeBytes"] = int(option_meta["sizeBytes"])
                planned_sizes.append(int(option_meta["sizeBytes"]))
        if not item.get("sceneGroupId"):
            group_info = entity_group_map.get(entity) or {}
            item["sceneGroupId"] = group_info.get("sceneId")
            item["groupKey"] = group_info.get("groupKey")
            item["bandNumber"] = item.get("bandNumber") or group_info.get("bandNumber")
    planned_total = sum(planned_sizes) if len(planned_sizes) == len(ready) else 0
    state_cb({
        "total_files": expected_count,
        "planned_total_bytes": planned_total,
        "download_total_bytes": planned_total,
        "phase": "transferring",
        "message": f"USGS returned {len(ready)} of {expected_count} requested Hyperion band files; downloading available files",
        "status": "downloading",
        "requestFailedCount": len(failed_items),
        "requestFailed": failed_items[:100],
    })

    folder = Path(destination)
    completed = []
    all_band_files = []
    all_quality_records = []
    all_processing_warnings = list(selection_warnings)
    for failed in failed_items[:100]:
        entity = str(failed.get("entityId") or failed.get("batchLabel") or "USGS M2M")
        reason = str(failed.get("errorMessage") or failed.get("message") or failed.get("error") or "download request failed")[:180]
        all_processing_warnings.append(f"{entity}: {reason}")
    total_bytes = 0
    started = time.monotonic()
    downloaded_by_group = {key: set() for key in group_expectations}
    completed_by_group = {key: 0 for key in group_expectations}
    for index, item in enumerate(ready, 1):
        if stop_cb():
            raise InterruptedError("Hyperion download stopped")
        entity = str(item.get("entityId") or "scene")
        group_key = str(item.get("groupKey") or "")
        group_info = group_expectations.get(group_key)
        folder_id = (str(item.get("sceneGroupId") or entity) + "_" + str(group_info.get("processingLevel") or "product")) if group_info else entity
        entity_dir = re.sub(r"[^A-Za-z0-9._-]+", "_", folder_id).strip("._") or "scene"
        product = str(item.get("productName") or item.get("productId") or "product")
        scene_dir = folder / entity_dir
        scene_dir.mkdir(parents=True, exist_ok=True)
        state_cb({
            "current_scene": str(item.get("sceneGroupId") or entity),
            "message": f"Downloading Hyperion file {index} of {expected_count}",
            "status": "downloading",
        })
        try:
            file_result = _stream_download(item, scene_dir, stop_cb, state_cb)
        except InterruptedError:
            raise
        except Exception as exc:
            error = f"{entity}: {type(exc).__name__}: {str(exc)[:180]}"
            failed_items.append({"entityId":entity,"productId":item.get("productId"),"errorMessage":error})
            all_processing_warnings.append(error)
            state_cb({"requestFailedCount":len(failed_items),"requestFailed":failed_items[:100],"active_files":{}})
            continue
        total_bytes += int(file_result.get("size") or 0)
        file_result.update({
            "entityId": entity, "productName": product,
            "bandNumber": item.get("bandNumber"), "sceneGroupId": item.get("sceneGroupId"),
            "groupKey": group_key,
        })
        try:
            processing = _process_hyperion_product(file_result, folder_id, folder, processing_options)
            file_result.update({
                "band_file_count": processing.get("band_file_count", 0),
                "band_files": processing.get("band_files", []),
                "verified_band_numbers": processing.get("verified_band_numbers", []),
                "quality_report": processing.get("quality_report"),
                "processing_warnings": processing.get("processing_warnings", []),
                "extracted_folder": processing.get("extracted_folder"),
            })
            all_band_files.extend(processing.get("band_files", []))
            all_quality_records.extend(processing.get("quality_records", []))
            all_processing_warnings.extend(processing.get("processing_warnings", []))
        except Exception as exc:
            warning = f"{entity}: file downloaded and verified, but band extraction/quality processing failed ({type(exc).__name__}: {str(exc)[:220]})."
            file_result["processing_warnings"] = [warning]
            all_processing_warnings.append(warning)
        completed.append(file_result)
        if group_key in completed_by_group:
            completed_by_group[group_key] += 1
        if group_key in downloaded_by_group:
            downloaded_by_group[group_key].update(int(n) for n in file_result.get("verified_band_numbers", []) if 1 <= int(n) <= 242)
        elapsed = max(.1, time.monotonic() - started)
        state_cb({
            "last_file": file_result, "completed_files": len(completed), "total_files": expected_count,
            "downloaded_bytes": total_bytes, "download_total_bytes": total_bytes,
            "speed_bps": total_bytes / elapsed,
            "progress": round(len(completed) * 100 / max(1, expected_count), 1),
        })

    quality_report = None
    if processing_options.get("qualityScreening") and all_quality_records:
        from spectral_quality import flag_exact_duplicates
        flag_exact_duplicates(all_quality_records)
        for record in all_quality_records:
            if record.get("duplicate_of"):
                all_processing_warnings.append(f"{record['scene_id']}: {record['filename']} is an exact duplicate of {record['duplicate_of']}; both retained.")
    if processing_options.get("qualityScreening") and processing_options.get("qualityReport", True) and all_quality_records:
        try:
            from spectral_quality import write_quality_report
            quality_report = write_quality_report(all_quality_records, folder / "Hyperion_Spectral_Quality_Report.csv")
        except Exception as exc:
            all_processing_warnings.append(f"Spectral quality report could not be written: {type(exc).__name__}: {str(exc)[:180]}")

    group_reports = []
    all_groups_complete = True
    for group_key, expectation in group_expectations.items():
        expected_calibrated = set(expectation.get("expectedCalibratedBandNumbers") or calibrated_set)
        catalog_bands = set(expectation.get("catalogBandNumbers") or [])
        available_bands = set(expectation.get("availableBandNumbers") or [])
        downloaded_bands = set(downloaded_by_group.get(group_key) or [])
        missing_catalog = sorted(expected_calibrated - catalog_bands) if catalog_bands else sorted(expected_calibrated - downloaded_bands)
        missing_available = sorted(expected_calibrated - available_bands) if available_bands else sorted(expected_calibrated - downloaded_bands)
        missing_downloaded = sorted(expected_calibrated - downloaded_bands)
        requested_count = len(expectation.get("requestedBandNumbers") or [])
        downloaded_files = int(completed_by_group.get(group_key) or 0)
        if catalog_bands:
            files_complete = downloaded_files >= requested_count and requested_count > 0
        else:
            # A scene-level archive is one requested file; inspect its extracted
            # band coverage rather than treating the archive count as 198 bands.
            files_complete = downloaded_files >= 1
            missing_catalog = []
            missing_available = []
        calibrated_complete = not missing_downloaded
        group_complete = files_complete and calibrated_complete and not missing_catalog and not missing_available
        if not group_complete:
            all_groups_complete = False
        group_reports.append({
            "sceneId": expectation.get("sceneId"),
            "processingLevel": expectation.get("processingLevel"),
            "catalogBandCount": expectation.get("catalogBandCountBeforeGroup",len(catalog_bands)),
            "availableBandCount": len(available_bands) if not expectation.get("fileGroupDownload") else len(calibrated_set & downloaded_bands),
            "requestedBandCount": requested_count,
            "downloadedFileCount": downloaded_files,
            "calibratedDownloadedCount": len(expected_calibrated & downloaded_bands),
            "expectedCalibratedBandCount": len(expected_calibrated),
            "missingCalibratedCatalogBands": missing_catalog,
            "missingCalibratedAvailableBands": missing_available,
            "missingCalibratedDownloadedBands": missing_downloaded,
            "downloadedBandNumbers": sorted(downloaded_bands),
            "complete": group_complete,
        })
    # Scene-level products must still be verified by their extracted calibrated
    # band numbers. If no scene-level band mapping is available, never claim full
    # spectral completeness solely because a single archive passed SHA-256.
    scene_level_groups = [g for g in group_expectations.values() if not g.get("catalogBandNumbers")]
    for expectation in scene_level_groups:
        scene_id = expectation.get("sceneId")
        group_key = next((k for k, v in group_expectations.items() if v is expectation), "")
        numbers = downloaded_by_group.get(group_key, set())
        if not set(expectation.get("expectedCalibratedBandNumbers") or calibrated_set).issubset(numbers):
            all_groups_complete = False

    missing_any = any(report.get("missingCalibratedDownloadedBands") for report in group_reports)
    requested_files_complete = len(completed) == expected_count
    status = "complete" if all_groups_complete and requested_files_complete and not failed_items else ("partial" if completed else "failed")
    calibrated_total = sum(int(report.get("calibratedDownloadedCount") or 0) for report in group_reports)
    calibrated_expected_total = sum(int(report.get("expectedCalibratedBandCount") or 198) for report in group_reports)
    missing_calibrated = sorted({
        band for report in group_reports for band in (report.get("missingCalibratedDownloadedBands") or [])
    })
    if status in ("partial", "failed"):
        summary = "; ".join(
            f"{r.get('sceneId')} {r.get('processingLevel')}: {r.get('calibratedDownloadedCount')}/{r.get('expectedCalibratedBandCount')} calibrated"
            for r in group_reports if not r.get("complete")
        )
        message = ("Partial Hyperion download; full calibrated-band completeness was not verified." if completed else "No Hyperion files were downloaded successfully.")
        if summary:
            message += " " + summary[:400]
    else:
        message = "All requested Hyperion calibrated channels were downloaded and verified."
    return {
        "status": status,
        "progress": round(len(completed) * 100 / max(1, expected_count), 1),
        "message": message,
        "files": completed,
        "output_folder": str(folder),
        "completed_files": len(completed),
        "total_files": expected_count,
        "requested_files": expected_count,
        "downloaded_bytes": total_bytes,
        "download_total_bytes": total_bytes,
        "band_files": all_band_files,
        "band_file_count": len(all_band_files),
        "quality_records": all_quality_records,
        "quality_report": quality_report,
        "processing_warnings": all_processing_warnings,
        "failedDownloads": failed_items[:100],
        "resolvedDownloadCount": len(ready),
        "downloadRequestSummary": {
            "requestedDownloadCount": expected_count,
            "requestBatchCount": len(request_batches),
            "requestBatches": request_batches,
            "initialAvailableCount": initial_available_count,
            "initialPreparingCount": initial_preparing_count,
            "resolvedDownloadCount": len(ready),
            "failedDownloadCount": len(failed_items),
            "remainingPreparingCount": len(preparing_ids),
            "retrievePollCount": retrieve_poll_count,
            "duplicateLabelsFound": len(duplicate_labels),
            "retrieveSnapshots": retrieve_snapshots[-100:],
        },
        "expectedCalibratedBandCount": calibrated_expected_total,
        "downloadedCalibratedBandCount": calibrated_total,
        "missingCalibratedBandNumbers": missing_calibrated,
        "groupReports": group_reports,
        "sceneCompleteness": "COMPLETE" if status == "complete" else "PARTIAL",
        "fileIntegrityVerified": bool(completed) and all(bool(item.get("sha256")) for item in completed),
        "sceneCompletenessVerified": status == "complete",
    }

