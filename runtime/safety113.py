"""Small internal safety helpers; no provider-specific search changes."""
import errno, json, os, shutil, tempfile, hashlib
from pathlib import Path

def atomic_bytes(path, data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=path.name+".",suffix=".tmp",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        Path(tmp).unlink(missing_ok=True)

def atomic_json(path, data):
    atomic_bytes(path,json.dumps(data,ensure_ascii=False,indent=2).encode("utf-8"))

def load_json(path):
    try:
        data=json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError): return {}

def require_space(path, needed=0):
    path=Path(path)
    while not path.exists() and path.parent!=path:path=path.parent
    free=shutil.disk_usage(path).free
    # Known bytes plus small safety margin; unknown transfers recheck per chunk.
    if free < max(0,int(needed or 0))+16*1024*1024:
        raise OSError(errno.ENOSPC,"Insufficient free disk space")

def strong_etag(headers):
    tag=str(headers.get("ETag") or "").strip()
    return tag if len(tag)>=2 and tag.startswith('"') and tag.endswith('"') and not tag.startswith("W/") else ""

def file_hash(path):
    with open(path,"rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def raster_validate(path,check=lambda:None):
    import rasterio
    with rasterio.open(path) as ds:
        if not ds.crs or not ds.count or ds.width<1 or ds.height<1:raise ValueError("Invalid raster geometry")
        for i in ds.indexes:
            for _,window in ds.block_windows(i):
                check();ds.read(i,window=window);ds.read_masks(i,window=window)
        return {"bands":ds.count,"dimensions":[ds.height,ds.width],"crs":str(ds.crs),"all_blocks_read":True}
