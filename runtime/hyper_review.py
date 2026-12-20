"""Catalog-only EMIT scene evaluation and non-downloading asset checks."""
from datetime import datetime
import math
import re
from urllib.parse import urlparse
from shapely.geometry import Polygon, shape, mapping
from shapely.ops import unary_union
import hyperspectral as emit

def _rings(value):
    # CMR legacy granule JSON uses whitespace-delimited latitude longitude pairs.
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _rings(item)

def footprint(row):
    polygons = []
    for ring in _rings(row.get("polygon", [])):
        try:
            values = [float(x) for x in ring.split()]
            if len(values) < 6 or len(values) % 2:
                return None
            points = list(zip(values[1::2], values[::2]))
            if any(not (-180 <= x <= 180 and -90 <= y <= 90) for x, y in points):
                return None
            # Avoid an erroneous whole-world polygon for antimeridian scenes.
            if max(x for x,y in points) - min(x for x,y in points) > 180:
                return None
            p = Polygon(points)
            if not p.is_valid or p.area <= 0:
                return None
            polygons.append(p)
        except (ValueError, TypeError):
            return None
    return unary_union(polygons) if polygons else None

def _ring_area(coords):
    # Spherical approximation, with longitude/latitude edges; latitude weighting
    # prevents treating equal degrees in latitude/longitude as equal metres.
    points = list(coords)
    return abs(sum(math.radians(x2-x1) *
                   (math.sin(math.radians(y1))+math.sin(math.radians(y2)))
                   for (x1,y1),(x2,y2) in zip(points, points[1:]))) / 2

def spherical_area(geom):
    if geom.is_empty:
        return 0
    if geom.geom_type == "Polygon":
        return max(0, _ring_area(geom.exterior.coords) -
                   sum(_ring_area(r.coords) for r in geom.interiors))
    if hasattr(geom, "geoms"):
        return sum(spherical_area(g) for g in geom.geoms)
    return 0

def _date(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z","+00:00")).date()
    except (ValueError, TypeError):
        return None

def _pct(value):
    try:
        v = float(value)
        return v if math.isfinite(v) and 0 <= v <= 100 else None
    except (ValueError, TypeError):
        return None

def candidates(row):
    try:
        return emit.emit_assets_for_granule(row)
    except ValueError:
        # Keep the actually known subset if the required set cannot be resolved.
        found = {}
        for asset in [*(row.get("assets") or []), *({"url": u} for u in row.get("links") or [])]:
            try:
                k, name, url = emit._safe_emit_asset(asset.get("url"))
                found[k] = {"type": k, "filename": name, "url": url}
            except (ValueError, TypeError):
                continue
        return [found[k] for k in emit.EMIT_REQUIRED_ASSETS if k in found]

def annotate(rows, area, start, end):
    a = shape(area.get("geometry", area))
    if a.geom_type not in ("Polygon", "MultiPolygon") or not a.is_valid or a.is_empty:
        raise ValueError("area")
    denominator = spherical_area(a)
    if denominator <= 0:
        raise ValueError("area")
    start, end = _date(start), _date(end)
    if not start or not end or start > end:
        raise ValueError("date")
    for row in rows:
        foot = footprint(row)
        coverage = None
        if foot is not None:
            coverage = round(min(100, max(0, spherical_area(a.intersection(foot))/denominator*100)), 2)
        files = candidates(row)
        kinds = [f["type"] for f in files]
        cloud = _pct(row.get("cloud"))
        captured = _date(row.get("start"))
        recency = None if captured is None else min(1, max(0, (captured-start).days/max(1,(end-start).days))) if start != end else 1
        # Unknown factors have no weight rather than being treated as failures.
        factors = [(50, None if coverage is None else coverage/100),
                   (25, len(kinds)/3),
                   (15, None if cloud is None else 1-cloud/100),
                   (10, recency)]
        weight = sum(w for w,v in factors if v is not None)
        score = round(100*sum(w*v for w,v in factors if v is not None)/weight) if weight else None
        row["review"] = {
            "coverage": coverage, "footprint": mapping(foot) if foot is not None else None,
            "cloud": cloud, "recency": recency, "score": score, "score_weight": weight,
            "files": [{"type": f["type"], "derived": bool(f.get("derived_from_official_granule_pattern"))} for f in files],
            "missing": [k for k in emit.EMIT_REQUIRED_ASSETS if k not in kinds],
            "suggested": False
        }
    # Do not recommend a scene whose intersection or expected file set is unknown.
    eligible = [r for r in rows if (r["review"]["coverage"] or 0)>0 and not r["review"]["missing"]]
    if eligible:
        best = max(eligible,key=lambda r:(r["review"]["score"],r["review"]["coverage"],r.get("start") or ""))
        best["review"]["suggested"] = True
    rows.sort(key=lambda r: (r["review"]["suggested"], r["review"]["coverage"] is not None,
                             r["review"]["score"] if r["review"]["score"] is not None else -1), reverse=True)
    return rows

def _check(asset, token):
    """Read at most the eight signature bytes; never save an image or claim full integrity."""
    result = {"type": asset["type"], "status": "unverified", "bytes": None}
    headers = {"Authorization": "Bearer "+token, "Range": "bytes=0-7",
               "Accept": "application/octet-stream", "Accept-Encoding": "identity",
               "User-Agent": "GeoSat/1.0.4 EMIT preview"}
    try:
        with emit._emit_request(asset["url"], token, headers, stream=True, timeout=(8,15)) as response:
            code = response.status_code
            if code in (401,403):
                result["status"] = "auth"
            elif code == 404:
                result["status"] = "not_found"
            elif code in (200,206):
                if urlparse(response.url).scheme != "https":
                    return result
                if response.raw.read(8) != emit.HDF5_SIGNATURE:
                    result["status"] = "auth" if urlparse(response.url).hostname == "urs.earthdata.nasa.gov" and "html" in response.headers.get("Content-Type","").lower() else "unexpected"
                    return result
                result["status"] = "reachable"
                if code == 206:
                    m = re.fullmatch(r"bytes\s+0-7/(\d+)",response.headers.get("Content-Range",""),re.I)
                    size = int(m.group(1)) if m else 0
                else:
                    size = int(response.headers.get("Content-Length","0")) if response.headers.get("Content-Length","").isdigit() else 0
                if size >= 8:
                    result["bytes"] = size
            else:
                result["status"] = "unavailable"
    except Exception:
        result["status"] = "unavailable"
    return result

def preflight(row, token, stop=lambda: False):
    available = {f["type"]: f for f in candidates(row)}
    checks = []
    for kind in emit.EMIT_REQUIRED_ASSETS:
        if kind not in available:
            checks.append({"type":kind,"status":"missing","bytes":None})
        elif not token:
            checks.append({"type":kind,"status":"auth","bytes":None})
        elif stop():
            checks.append({"type":kind,"status":"unverified","bytes":None})
        else:
            checks.append(_check(available[kind],token))
    return {"files": checks, "known": sum(f["bytes"] is not None for f in checks),
            "reachable": sum(f["status"]=="reachable" for f in checks),
            "bytes": sum(f["bytes"] or 0 for f in checks)}
