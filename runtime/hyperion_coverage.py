"""USGS official coverage-map fallback, used only when the catalog lacks geometry.

Coverage polygons are evidence of spatial overlap, not proof of downloadable
products. No acquisition is presented solely from an inferred path/row.
"""
from pathlib import Path
import io, os, re, zipfile, uuid
import requests
from shapely.geometry import shape, mapping, box

COVERAGE_URL = "https://dds.cr.usgs.gov/ee-data/coveragemaps/shp/ee/eo1_hyp_pub/eo1_hyp_pub.zip"
MAX_BYTES = 120 * 1024 * 1024

def read_coverage(path, area, start, end, stop_cb=None):
    import shapefile
    from rasterio.crs import CRS
    from rasterio.warp import transform_geom
    from hyperion import _scene_date, _record_scene_id, _spherical_area
    aoi = shape(area.get("geometry",area))
    matches = {}
    recognized = 0
    with zipfile.ZipFile(path) as archive:
        shp = [i for i in archive.infolist() if i.filename.lower().endswith(".shp")]
        if not shp: raise ValueError("USGS coverage archive contains no shapefile")
        members = {i.filename.lower():i for i in archive.infolist()}
        for member in shp:
            base = member.filename[:-4].lower()
            required = [members.get(base+ext) for ext in (".shp",".shx",".dbf",".prj")]
            if not all(required): continue
            if sum(i.file_size for i in required) > MAX_BYTES * 4: raise ValueError("USGS coverage files exceed safe size")
            prj = CRS.from_wkt(archive.read(required[3]).decode("utf-8-sig"))
            reader = shapefile.Reader(shp=io.BytesIO(archive.read(required[0])),
                                      shx=io.BytesIO(archive.read(required[1])),
                                      dbf=io.BytesIO(archive.read(required[2])), encodingErrors="replace")
            try:
                for i, sr in enumerate(reader.iterShapeRecords()):
                    if i%250==0 and stop_cb and stop_cb(): raise InterruptedError("Coverage verification stopped")
                    sid = next((sid for v in sr.record if (sid := _record_scene_id({"entityId":str(v).strip()}))), "")
                    if not sid: continue
                    recognized += 1
                    date = _scene_date({"entityId":sid})
                    if not date or not start <= date <= end: continue
                    if sr.shape.shapeType not in (5,15,25): continue
                    if prj == CRS.from_epsg(4326) and not box(*sr.shape.bbox).intersects(aoi): continue
                    # Shapefile ring order can differ; GeoJSON conversion preserves holes.
                    geom = sr.shape.__geo_interface__
                    if prj != CRS.from_epsg(4326):
                        geom = transform_geom(prj, "EPSG:4326", geom)
                    foot = shape(geom)
                    if not foot.is_valid: foot = foot.buffer(0)
                    if foot.is_empty or foot.geom_type not in ("Polygon","MultiPolygon"): continue
                    if not (-180<=foot.bounds[0]<=foot.bounds[2]<=180 and -90<=foot.bounds[1]<=foot.bounds[3]<=90): continue
                    if _spherical_area(foot.intersection(aoi)) <= 0: continue
                    if sid in matches: foot = shape(matches[sid]).union(foot)
                    matches[sid] = mapping(foot)
            finally:
                reader.close()
    if not recognized: raise ValueError("Coverage shapefile schema has no recognizable Hyperion scene IDs")
    return {"status":"loaded","matches":matches,"recognizedRecords":recognized}

def lookup(cache, area, start, end, stop_cb=None):
    cache = Path(cache)
    if cache.is_file():
        try: return read_coverage(cache, area, start, end, stop_cb)
        except InterruptedError: raise
        except Exception: pass
    part = cache.with_name(cache.name+"."+uuid.uuid4().hex+".part")
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        with requests.get(COVERAGE_URL, stream=True, timeout=(6,15)) as response:
            response.raise_for_status()
            from urllib.parse import urlparse
            if not (urlparse(response.url).hostname or "").endswith(".usgs.gov"):
                raise ValueError("Unexpected coverage archive host")
            count=0
            with part.open("wb") as out:
                for chunk in response.iter_content(1024*1024):
                    if stop_cb and stop_cb(): raise InterruptedError("Coverage verification stopped")
                    count += len(chunk)
                    if count > MAX_BYTES: raise ValueError("Coverage archive exceeds safe size")
                    out.write(chunk)
        result = read_coverage(part, area, start, end, stop_cb)
        os.replace(part,cache)
        return result
    except InterruptedError: raise
    except Exception as exc:
        return {"status":"unavailable: "+str(exc)[:160],"matches":{}}
    finally:
        part.unlink(missing_ok=True)
