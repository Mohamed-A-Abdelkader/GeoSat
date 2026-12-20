"""
Hyperspectral provider adapters.
Only implement endpoints whose public API and access requirements are documented.
"""
import requests
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, unquote
import re, os, time, hashlib, json, threading, concurrent.futures
from contextlib import contextmanager
from safety113 import atomic_json,load_json,require_space,strong_etag,file_hash

CMR_GRANULES = "https://cmr.earthdata.nasa.gov/search/granules.json"
EMIT_COLLECTIONS = {
    "emit_l1b": "EMITL1BRAD",
    "emit_l2a": "EMITL2ARFL",
}

def search_emit(area, start_date, end_date, token, limit=50, product="emit_l2a"):
    if product not in EMIT_COLLECTIONS:
        raise ValueError("product")
    # Accept GeoJSON Polygon / MultiPolygon and send its bounding box to CMR.
    coords = []
    geom = area.get("geometry", area) if area.get("type") == "Feature" else area
    if geom.get("type") == "Polygon":
        coords = geom["coordinates"][0]
    elif geom.get("type") == "MultiPolygon":
        coords = [pt for poly in geom["coordinates"] for pt in poly[0]]
    else:
        raise ValueError("area")
    xs=[p[0] for p in coords]; ys=[p[1] for p in coords]
    limit=max(1,min(50000,int(limit)))
    page_size=min(2000,limit)
    params = {
        "short_name": EMIT_COLLECTIONS[product],
        "temporal": f"{start_date}T00:00:00Z,{end_date}T23:59:59Z",
        "bounding_box": f"{min(xs)},{min(ys)},{max(xs)},{max(ys)}",
        "page_size": page_size,
        "sort_key": "-start_date",
    }
    headers={"Accept":"application/json"}
    # CMR catalog metadata is publicly searchable; attach EDL token only when supplied.
    if token:
        headers["Authorization"]=f"Bearer {token}"
    entries=[];seen=set();fingerprints=set()
    page_num=1;pages_fetched=0
    while len(entries)<limit and pages_fetched<min(50000,limit*2+1):
        page_params=dict(params,page_num=page_num)
        r=requests.get(CMR_GRANULES,params=page_params,headers=headers,timeout=(15,60))
        if r.status_code in (401,403):
            raise ValueError("NASA")
        r.raise_for_status()
        pages_fetched+=1
        batch=r.json().get("feed",{}).get("entry",[])
        if not isinstance(batch,list) or not batch:
            break
        keys=tuple(str(e.get("producer_granule_id") or e.get("id") or "") for e in batch)
        if keys in fingerprints:break
        fingerprints.add(keys)
        for e,key in zip(batch,keys):
            if key and key in seen:continue
            if key:seen.add(key)
            entries.append(e)
            if len(entries)>=limit:break
        page_num+=1
    out=[]
    for e in entries[:limit]:
        links=[]; assets=[]
        for link in e.get("links",[]):
            href=link.get("href","")
            if href.startswith("https://") and not link.get("inherited") and not link.get("rel","").endswith("/metadata"):
                links.append(href)
                name=unquote(urlparse(href).path.rsplit('/',1)[-1])
                match=re.match(r"(EMIT_L2A_(?:RFLUNCERT|RFL|MASK)_\d+_\d{8}T\d{6}_\d+_\d+)\.nc$",name,re.I)
                if match:
                    product_type=re.search(r"EMIT_L2A_(RFLUNCERT|RFL|MASK)_",name,re.I).group(1).upper()
                    assets.append({"type":product_type,"filename":name,"url":href})
        out.append({
            "id":e.get("producer_granule_id") or e.get("title"),
            "title":e.get("title"),
            "start":e.get("time_start"),
            "updated":e.get("updated"),
            "collection":e.get("collection_concept_id"),
            "size":e.get("granule_size"),
            "cloud":e.get("cloud_cover"),
            "links":links,
            "assets":assets,
            "polygon":e.get("polygons",[]),
            "dataset":EMIT_COLLECTIONS[product],
            "download_requires_earthdata_login":True,
            "download_auth_status":"token_saved_not_validated" if token else "user_authorization_required",
        })
    return {"provider":"NASA CMR / LP DAAC","product":product,"count":len(out),"rows":out,"pagination":{"pageSize":page_size,"pagesFetched":pages_fetched,"requestedLimit":limit}}


EMIT_REQUIRED_ASSETS = ("RFL", "RFLUNCERT", "MASK")
EMIT_FILE_RE = re.compile(r"^EMIT_L2A_(RFLUNCERT|RFL|MASK)_\d+_\d{8}T\d{6}_\d+_\d+\.nc$", re.I)
EMIT_ALLOWED_HOSTS = ("data.lpdaac.earthdatacloud.nasa.gov", "data.lpdaac.earthdata.nasa.gov")
HDF5_SIGNATURE = b"\x89HDF\r\n\x1a\n"

# Conservative global cap: three active HTTPS requests across all EMIT files/chunks.
_EMIT_NET_SEMAPHORE = threading.BoundedSemaphore(3)
_EMIT_CHUNK_BYTES = 64 * 1024 * 1024
_EMIT_PARALLEL_THRESHOLD = 128 * 1024 * 1024


def _safe_emit_asset(url):
    parsed=urlparse(str(url or ""))
    if parsed.scheme != "https" or parsed.hostname not in EMIT_ALLOWED_HOSTS:
        raise ValueError("EMIT asset URL is not an approved NASA LP DAAC HTTPS link")
    filename=unquote(parsed.path.rsplit("/",1)[-1])
    m=EMIT_FILE_RE.match(filename)
    if not m:
        raise ValueError("NASA CMR did not provide a recognized EMIT L2A NetCDF asset")
    return m.group(1).upper(), filename, url


def emit_assets_for_granule(granule):
    """Return only the three official L2A NetCDF assets; derive sibling URLs only from a verified RFL link."""
    found={}
    for asset in granule.get("assets",[]) or []:
        try:
            kind,name,url=_safe_emit_asset(asset.get("url"))
            found[kind]={"type":kind,"filename":name,"url":url}
        except ValueError:
            continue
    for url in granule.get("links",[]) or []:
        try:
            kind,name,valid_url=_safe_emit_asset(url)
            found[kind]={"type":kind,"filename":name,"url":valid_url}
        except ValueError:
            continue
    # LP DAAC documents one granule as three co-located NetCDF4 files. Prefer a direct
    # RFL data URL; if CMR exposes only the official browse PNG, use its same-granule
    # directory and the documented product filename pattern for the three NetCDF files.
    base_url=None; stem=None
    if "RFL" in found:
        rfl=found["RFL"]; parsed=urlparse(rfl["url"])
        base_url=parsed._replace(path=parsed.path.rsplit("/",1)[0]+"/").geturl()
        stem=rfl["filename"][:-3]
    else:
        granule_id=str(granule.get("id") or "")
        if granule_id.startswith("EMIT_L2A_RFL_"):
            for raw_url in granule.get("links",[]) or []:
                parsed=urlparse(str(raw_url))
                filename=unquote(parsed.path.rsplit("/",1)[-1])
                if parsed.scheme=="https" and parsed.hostname in EMIT_ALLOWED_HOSTS and filename==granule_id+".png" and "/EMITL2ARFL.001/" in parsed.path:
                    base_url=parsed._replace(path=parsed.path.rsplit("/",1)[0]+"/").geturl();stem=granule_id
                    break
    if base_url and stem and not all(k in found for k in EMIT_REQUIRED_ASSETS):
        for kind in EMIT_REQUIRED_ASSETS:
            if kind in found: continue
            sibling=stem.replace("EMIT_L2A_RFL_",f"EMIT_L2A_{kind}_",1)+".nc"
            sibling_url=base_url+sibling
            found[kind]={"type":kind,"filename":sibling,"url":sibling_url,"derived_from_official_granule_pattern":True}
    missing=[k for k in EMIT_REQUIRED_ASSETS if k not in found]
    if missing:
        raise ValueError("NASA CMR did not expose the complete EMIT product set; missing: "+", ".join(missing))
    return [found[k] for k in EMIT_REQUIRED_ASSETS]


def _netcdf_science(path, kind=None):
    """Decode the named science variable; sample the first/middle/last pixels.
    This is a container/readability check, not a spectral-quality certification.
    """
    import rasterio
    from rasterio.windows import Window
    path=Path(path)
    if not path.is_file() or path.stat().st_size<1024:raise ValueError("Downloaded file is empty or too small")
    with path.open("rb") as f:sig=f.read(8)
    if sig!=HDF5_SIGNATURE and sig[:4] not in (b"CDF\x01",b"CDF\x02",b"CDF\x05"):
        raise ValueError("Downloaded response is not a NetCDF/HDF5 data file")
    variables={"RFL":("reflectance",),"RFLUNCERT":("reflectance_uncertainty",),"MASK":("mask",)}
    try:
        with rasterio.open(path) as root:
            candidates=list(root.subdatasets)
            if root.count: candidates.insert(0,str(path))
        if kind in variables:
            candidates=[f'NETCDF:"{path}":{v}' for v in variables[kind]]+[
                label for label in candidates if any(label.rstrip('"').split(":")[-1].split("/")[-1].casefold()==v for v in variables[kind])]
        for label in candidates:
            try:
                with rasterio.open(label) as ds:
                    if not ds.count or ds.width<1 or ds.height<1:continue
                    for band in sorted({1,(ds.count+1)//2,ds.count}):
                        for xx,yy in ((0,0),(ds.width//2,ds.height//2),(ds.width-1,ds.height-1)):
                            ds.read(band,window=Window(xx,yy,1,1))
                    return {"width":ds.width,"height":ds.height,"bands":ds.count,"variable":variables.get(kind,("readable dataset",))[0]}
            except (OSError,ValueError,rasterio.errors.RasterioError):continue
    except (OSError,ValueError,rasterio.errors.RasterioError):pass
    raise ValueError("EMIT NetCDF science variable is missing or unreadable: "+str(kind or "unknown"))

def _validate_netcdf4(path, kind=None):
    _netcdf_science(path,kind)
    return Path(path).stat().st_size

def _download_one(asset, folder, token, progress_cb, stop_cb, retries=3):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    kind,name,url=_safe_emit_asset(asset.get("url"))
    final=folder/name;part=folder/(name+".part");meta=folder/(name+".part.json")
    identity=name
    if final.is_file():
        try:
            size=_validate_netcdf4(final,kind)
            return {"type":kind,"filename":name,"size":size,"sha256":file_hash(final),"status":"already_verified"}
        except Exception:pass
    def reset():part.unlink(missing_ok=True);meta.unlink(missing_ok=True)
    last_error=None
    for attempt in range(1,retries+1):
        if stop_cb():raise InterruptedError("EMIT download cancelled")
        info=load_json(meta);offset=part.stat().st_size if part.exists() else 0
        tag=strong_etag({"ETag":info.get("etag")})
        if offset and (info.get("identity")!=identity or not tag or not isinstance(info.get("total"),int) or offset>=info["total"]):reset();offset=0
        headers={"Authorization":"Bearer "+token,"Accept":"application/octet-stream","Accept-Encoding":"identity","User-Agent":"GeoSat/1.0.13 EMIT downloader"}
        if offset:headers.update(Range=f"bytes={offset}-",**{"If-Range":tag})
        try:
            with _emit_request(url,token,headers,stream=True,timeout=(30,180)) as r:
                if r.status_code in (401,403):raise ValueError("NASA Earthdata authorization was rejected or expired; reconnect in Settings")
                if r.status_code==416:reset()
                r.raise_for_status()
                ct=r.headers.get("Content-Type","").lower()
                if "text/html" in ct or "application/json" in ct:raise ValueError("NASA returned a login/error page instead of NetCDF")
                if r.headers.get("Content-Encoding","identity").lower() not in ("","identity"):reset();raise ValueError("Unexpected content encoding")
                newtag=strong_etag(r.headers);length=r.headers.get("Content-Length")
                if length is not None and not str(length).isdigit():reset();raise IOError("Invalid Content-Length")
                length=int(length) if length is not None else None
                if r.status_code==206:
                    cr=re.fullmatch(r"bytes\s+(\d+)-(\d+)/(\d+)",r.headers.get("Content-Range",""),re.I)
                    if not offset or not cr or int(cr[1])!=offset or int(cr[2])!=int(cr[3])-1 or int(cr[3])!=info.get("total") or newtag!=tag or (length is not None and length!=int(cr[3])-offset):
                        reset();raise IOError("Inconsistent NASA HTTP Range response")
                    total=int(cr[3])
                elif r.status_code==200:reset();offset=0;total=length or 0
                else:reset();raise IOError("Unexpected NASA download status")
                require_space(folder,max(0,total-offset))
                atomic_json(meta,{"identity":identity,"etag":newtag,"total":total})
                done=offset
                with part.open("ab" if offset else "wb") as out:
                    for chunk in r.iter_content(chunk_size=4*1024*1024):
                        if stop_cb():raise InterruptedError("EMIT download cancelled")
                        if not chunk:continue
                        require_space(folder,len(chunk));out.write(chunk);done+=len(chunk)
                        if total and done>total:raise IOError("Unexpected excess bytes")
                        progress_cb(kind,done,total,name)
                    out.flush();os.fsync(out.fileno())
                if total and done!=total:raise IOError("Incomplete EMIT transfer")
            try:size=_validate_netcdf4(part,kind)
            except Exception:reset();raise
            digest=file_hash(part);part.replace(final);meta.unlink(missing_ok=True)
            return {"type":kind,"filename":name,"size":size,"sha256":digest,"status":"downloaded"}
        except InterruptedError:raise
        except ValueError:raise
        except Exception as exc:
            last_error=exc
            if attempt<retries:
                for _ in range(min(2**(attempt-1),8)*4):
                    if stop_cb():raise InterruptedError("EMIT download cancelled")
                    time.sleep(.25)
    raise RuntimeError(f"{name}: {type(last_error).__name__}: {last_error}")


class _RangeUnsupported(RuntimeError):
    pass


@contextmanager
def _emit_request(url, token, headers, **kwargs):
    """Hold a global connection slot for the entire streamed response lifetime."""
    with _EMIT_NET_SEMAPHORE:
        response=requests.get(url, headers=headers, allow_redirects=True, **kwargs)
        try:
            yield response
        finally:
            response.close()


def _probe_emit_range(url, token):
    headers={"Authorization":"Bearer "+token,"Range":"bytes=0-0","Accept":"application/octet-stream",
             "Accept-Encoding":"identity","User-Agent":"GeoSat/1.1 EMIT downloader"}
    with _emit_request(url,token,headers,stream=True,timeout=(30,90)) as response:
        if response.status_code in (401,403):
            raise ValueError("NASA Earthdata authorization was rejected or expired; reconnect the Earthdata token in Settings")
        if response.status_code==206:
            match=re.match(r"bytes\s+0-0/(\d+)",response.headers.get("Content-Range", ""),re.I)
            if match:
                return int(match.group(1)), strong_etag(response.headers)
        if response.status_code==200:
            length=response.headers.get("Content-Length")
            return (int(length) if length and length.isdigit() else 0), False
        response.raise_for_status()
        return 0,False


def _download_emit_range_segment(asset, folder, token, index, start, end, total, progress_cb, stop_cb, done_map, done_lock, retries=4):
    name=asset["filename"];url=asset["url"]
    part=Path(folder)/(name+f".part.seg{index:05d}")
    expected=end-start+1
    if part.exists() and part.stat().st_size>expected: part.unlink(missing_ok=True)
    if part.exists() and part.stat().st_size==expected:
        with done_lock: done_map[index]=expected; current=sum(done_map.values())
        progress_cb(asset["type"],current,total,name)
        return expected
    last_error=None
    for attempt in range(1,retries+1):
        if stop_cb(): raise InterruptedError("EMIT download cancelled")
        offset=part.stat().st_size if part.exists() else 0
        if offset>expected: part.unlink(missing_ok=True);offset=0
        if offset==expected:
            with done_lock: done_map[index]=expected; current=sum(done_map.values())
            progress_cb(asset["type"],current,total,name)
            return expected
        request_start=start+offset
        headers={"Authorization":"Bearer "+token,"Range":f"bytes={request_start}-{end}",
                 "Accept":"application/octet-stream","Accept-Encoding":"identity",
                 "If-Range":asset["_range_etag"],"User-Agent":"GeoSat/1.0.13 EMIT downloader"}
        retry_after=0
        try:
            with _emit_request(url,token,headers,stream=True,timeout=(30,180)) as response:
                if response.status_code in (429,500,502,503,504):
                    raw=response.headers.get("Retry-After","")
                    try: retry_after=max(0,min(30,int(raw)))
                    except Exception: retry_after=0
                    raise IOError(f"NASA download endpoint temporarily returned HTTP {response.status_code}")
                if response.status_code in (401,403):
                    raise ValueError("NASA Earthdata authorization was rejected or expired; reconnect the Earthdata token in Settings")
                if response.status_code==200:
                    raise _RangeUnsupported("NASA endpoint stopped honoring HTTP Range requests; partial segments were preserved")
                if response.status_code==416 and offset==expected:
                    return expected
                if response.status_code!=206:
                    response.raise_for_status()
                cr=re.match(r"bytes\s+(\d+)-(\d+)/(\d+)",response.headers.get("Content-Range", ""),re.I)
                if not cr or int(cr.group(1))!=request_start or int(cr.group(2))!=end or int(cr.group(3))!=total or strong_etag(response.headers)!=asset["_range_etag"] or response.headers.get("Content-Encoding","identity").lower() not in ("","identity"):
                    raise _RangeUnsupported("NASA returned an inconsistent range or changed validator")
                ctype=response.headers.get("Content-Type", "").lower()
                if "text/html" in ctype or "application/json" in ctype:
                    raise ValueError("NASA returned a login/error page instead of the NetCDF file")
                mode="ab" if offset else "wb"
                received=0
                with part.open(mode) as out:
                    for chunk in response.iter_content(chunk_size=4*1024*1024):
                        if stop_cb(): raise InterruptedError("EMIT download cancelled")
                        if not chunk: continue
                        require_space(folder,len(chunk));out.write(chunk);received+=len(chunk)
                        with done_lock:
                            done_map[index]=offset+received;current=sum(done_map.values())
                        progress_cb(asset["type"],current,total,name)
                    out.flush();os.fsync(out.fileno())
                expected_response=int(cr.group(2))-request_start+1
                if received!=expected_response or part.stat().st_size!=expected:
                    raise IOError(f"Incomplete segment {index+1}: {part.stat().st_size} of {expected} bytes")
                return expected
        except (InterruptedError,ValueError,_RangeUnsupported):
            raise
        except Exception as exc:
            last_error=exc
            if attempt<retries: time.sleep(retry_after or min(2**(attempt-1),12))
    raise RuntimeError(f"{name} segment {index+1}: {type(last_error).__name__}: {last_error}")


def _download_one_parallel(asset, folder, token, progress_cb, stop_cb, retries=3):
    """Range-resumable downloader. Falls back to the original stream path if Range is unsupported."""
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    kind,name,url=_safe_emit_asset(asset.get("url"))
    final=folder/name;part=folder/(name+".part")
    if final.is_file():
        try:
            size=_validate_netcdf4(final,kind);digest=hashlib.sha256()
            with final.open("rb") as f:
                for chunk in iter(lambda:f.read(4*1024*1024),b""):digest.update(chunk)
            return {"type":kind,"filename":name,"size":size,"sha256":digest.hexdigest(),"status":"already_verified"}
        except Exception: pass
    total,validator=_probe_emit_range(url,token)
    if not validator or total<_EMIT_PARALLEL_THRESHOLD:
        return _download_one(asset,folder,token,progress_cb,stop_cb,retries=retries)
    asset=dict(asset,_range_etag=validator)
    segment_meta=folder/(name+".segments.json")
    identity={"name":name,"total":total,"etag":validator,"chunkBytes":_EMIT_CHUNK_BYTES}
    if load_json(segment_meta)!=identity:
        for old in folder.glob(name+".part.seg*"):old.unlink(missing_ok=True)
    atomic_json(segment_meta,identity)
    existing=sum(f.stat().st_size for f in folder.glob(name+".part.seg*"))
    require_space(folder,max(0,total-existing)+total)
    segment_count=(total+_EMIT_CHUNK_BYTES-1)//_EMIT_CHUNK_BYTES
    done_map={};done_lock=threading.Lock()
    ranges=[]
    for i in range(segment_count):
        a=i*_EMIT_CHUNK_BYTES;b=min(total-1,a+_EMIT_CHUNK_BYTES-1)
        ranges.append((i,a,b))
    # At most three network requests are active globally, including other EMIT files.
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3,thread_name_prefix="emit-range") as pool:
            futures=[pool.submit(_download_emit_range_segment,asset,folder,token,i,a,b,total,progress_cb,stop_cb,done_map,done_lock,retries) for i,a,b in ranges]
            for future in concurrent.futures.as_completed(futures):
                future.result()
    except _RangeUnsupported:
        # The origin/proxy changed behavior after the probe. Discard only segment fragments,
        # then use the established single-stream resumable path rather than risk a bad merge.
        for i,_,_ in ranges:(folder/(name+f".part.seg{i:05d}")).unlink(missing_ok=True)
        segment_meta.unlink(missing_ok=True)
        return _download_one(asset,folder,token,progress_cb,stop_cb,retries=retries)
    if stop_cb(): raise InterruptedError("EMIT download cancelled")
    # Assemble only after every segment is present and has the expected byte count.
    with part.open("wb") as out:
        for i,a,b in ranges:
            seg=folder/(name+f".part.seg{i:05d}")
            expected=b-a+1
            if not seg.is_file() or seg.stat().st_size!=expected:
                raise IOError(f"Missing or incomplete EMIT segment {i+1}/{segment_count}")
            with seg.open("rb") as src:
                for chunk in iter(lambda:src.read(8*1024*1024),b""):out.write(chunk)
        out.flush();os.fsync(out.fileno())
    if part.stat().st_size!=total:
        raise IOError(f"Assembled EMIT file has {part.stat().st_size} bytes; expected {total}")
    try:_validate_netcdf4(part,kind)
    except Exception:
        part.unlink(missing_ok=True)
        for i,_,_ in ranges:(folder/(name+f".part.seg{i:05d}")).unlink(missing_ok=True)
        segment_meta.unlink(missing_ok=True);raise
    digest=hashlib.sha256()
    with part.open("rb") as f:
        for chunk in iter(lambda:f.read(4*1024*1024),b""):digest.update(chunk)
    size=part.stat().st_size;part.replace(final)
    for i,_,_ in ranges:(folder/(name+f".part.seg{i:05d}")).unlink(missing_ok=True)
    segment_meta.unlink(missing_ok=True)
    return {"type":kind,"filename":name,"size":size,"sha256":digest.hexdigest(),"status":"downloaded_parallel_range"}


def download_emit_granules(granules, token, output_root, progress_cb, state_cb, stop_cb):
    """Download the three official EMIT L2A products concurrently, using resumable HTTP ranges when supported."""
    if not token: raise ValueError("NASA Earthdata token is missing; connect NASA Earthdata in Settings")
    if not granules: raise ValueError("No EMIT scenes selected")
    output_root=Path(output_root);output_root.mkdir(parents=True,exist_ok=True)
    reports=[];total_files=len(granules)*3;completed=0
    for granule in granules:
        if stop_cb():raise InterruptedError("EMIT download cancelled")
        granule_id=str(granule.get("id") or granule.get("title") or "EMIT_scene")
        safe_id=re.sub(r"[^A-Za-z0-9_.-]+","_",granule_id)
        folder=output_root/safe_id;folder.mkdir(parents=True,exist_ok=True)
        assets=emit_assets_for_granule(granule)
        report={"granule_id":granule_id,"folder":str(folder),"files":[],"status":"downloading"}
        state_cb({"current_scene":granule_id,"current_folder":str(folder),"completed_files":completed,"total_files":total_files,"status":"downloading"})
        completed_lock=threading.Lock()
        def run_asset(asset):
            def on_progress(kind,done,total,name):
                progress_cb({"current_file":name,"file_type":kind,"file_bytes":done,"file_total_bytes":total,
                             "completed_files":completed,"total_files":total_files,"current_scene":granule_id})
            return _download_one_parallel(asset,folder,token,on_progress,stop_cb)
        results=[]
        with concurrent.futures.ThreadPoolExecutor(max_workers=3,thread_name_prefix="emit-product") as pool:
            future_map={pool.submit(run_asset,asset):asset for asset in assets}
            for future in concurrent.futures.as_completed(future_map):
                result=future.result();results.append(result)
                with completed_lock: completed+=1;done=completed
                state_cb({"completed_files":done,"total_files":total_files,"current_scene":granule_id,
                          "current_folder":str(folder),"last_file":result})
        report["files"]=sorted(results,key=lambda f:EMIT_REQUIRED_ASSETS.index(f["type"]))
        if len(report["files"])!=3 or {f["type"] for f in report["files"]}!=set(EMIT_REQUIRED_ASSETS):
            raise RuntimeError("EMIT product incomplete: all RFL, RFLUNCERT and MASK files are required")
        dimensions={}
        for f in report["files"]:
            dimensions[f["type"]]=_netcdf_science(folder/f["filename"],f["type"])
        if len({(v["width"],v["height"]) for v in dimensions.values()})!=1 or dimensions["RFL"]["bands"]!=dimensions["RFLUNCERT"]["bands"]:
            raise ValueError("EMIT product dimensions are incompatible")
        report["status"]="complete"
        manifest={"provider":"NASA LP DAAC","collection":"EMITL2ARFL.001","granule_id":granule_id,
                  "acquisition_date":granule.get("start"),"downloaded_utc":datetime.now(timezone.utc).isoformat(),
                  "files":report["files"],"download":{"parallel_product_files":True,"http_range_used":any(f.get("status")=="downloaded_parallel_range" for f in report["files"]),"global_max_active_requests":3},
                  "validation":{"all_three_products_present":True,"netcdf_signature_checked":True,"science_variables_sampled":True,"compatible_dimensions":True,"dimensions":dimensions,"sha256_recorded":True}}
        atomic_json(folder/"GeoSat_EMIT_manifest.json",manifest)
        reports.append(report)
    return {"status":"complete","granules":reports,"completed_files":completed,"total_files":total_files,
            "output_folder":str(output_root)}

