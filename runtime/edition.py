import base64,hashlib,json,math,os,re,shutil,threading,time,zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np,rasterio as rio,requests
from rasterio.warp import reproject,transform_bounds,transform_geom
from rasterio.features import geometry_mask
from rasterio.io import MemoryFile
from shapely.geometry import mapping,shape,box
import core,multi,quality
from safety113 import require_space

home=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'GeoSat'
locks=defaultdict(threading.Lock)
rate=0
traffic={}
def digest(path):
    with open(path,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def gate(s):
    while s.get('paused') and not s.get('stop'):time.sleep(.2)
    if s.get('stop'):raise InterruptedError()

def transfer(url,path,headers,tick,session=None):
    part=path.with_suffix('.part');tag=path.with_suffix('.etag')
    oldtag=tag.read_text() if part.exists() and tag.exists() else ''
    # If-Range requires a strong validator; weak ETags cannot safely resume.
    size=part.stat().st_size if oldtag and not oldtag.startswith('W/') else 0
    h=dict(headers,**{'Accept-Encoding':'identity'})
    if size:h.update({'Range':f'bytes={size}-','If-Range':oldtag})
    with (session or requests).get(url,headers=h,stream=True,timeout=(12,60)) as r:
        if r.status_code==416:
            tag.unlink(missing_ok=True);part.unlink(missing_ok=True)
        r.raise_for_status()
        ct=r.headers.get('Content-Type','').lower()
        if 'text/html' in ct:raise ValueError('login')
        if r.headers.get('Content-Encoding','identity').lower() not in ('','identity'):raise ValueError('unexpected content encoding')
        etag=r.headers.get('ETag') or r.headers.get('Last-Modified')
        if r.status_code==206:
            m=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',r.headers.get('Content-Range',''))
            if not size or not m or int(m[1])!=size or int(m[2])!=int(m[3])-1 or (etag and etag!=oldtag):
                tag.unlink(missing_ok=True);part.unlink(missing_ok=True);raise ValueError('invalid resume response')
            total=int(m[3]);expected=total-size
        elif r.status_code==200:
            size=0;total=int(r.headers.get('Content-Length',0));expected=total
        else:raise ValueError('unexpected download status')
        # Remove old validator before truncation to avoid associating new bytes with old data after interruption.
        if not size:tag.unlink(missing_ok=True)
        require_space(path.parent,max(0,total-size) if total else 0)
        with part.open('ab' if size else 'wb') as out:
            if etag and not etag.startswith('W/'):tag.write_text(etag)
            elif not size:tag.unlink(missing_ok=True)
            start=time.monotonic()
            for chunk in r.iter_content(256*1024):
                if not chunk:continue
                require_space(path.parent,len(chunk));out.write(chunk);tick(out.tell(),total)
                done=out.tell()-size
                speed=done/max(time.monotonic()-start,.01)
                traffic.update(speed=round(speed/1048576,2),eta=round(max(0,total-out.tell())/speed) if total and speed else None,stamp=time.monotonic())
            out.flush();os.fsync(out.fileno())
        if not part.stat().st_size or (total and part.stat().st_size!=total):raise IOError('size')
    part.replace(path);tag.unlink(missing_ok=True)

def acquire(url,token,tick):
    key=hashlib.sha256(url.encode()).hexdigest()
    cache=home/'Downloads';cache.mkdir(exist_ok=True,parents=True)
    jp2=__import__('cdse').filename(url).lower().endswith('.jp2')
    file=cache/(key+('.tif' if jp2 or url.lower().endswith(('.tif','.tiff')) else '.dat'))
    checksum=file.with_suffix('.sha256')
    with locks[key]:
        def validate():
            if file.suffix=='.tif':
                with rio.open(file) as d:
                    if not d.crs or not d.count:raise ValueError('invalid raster')
                    for x,y in ((0,0),(d.width//2,d.height//2),(d.width-1,d.height-1)):
                        d.read(1,window=rio.windows.Window(x,y,1,1))
        if file.exists() and checksum.exists():
            try:
                if digest(file)==checksum.read_text():
                    validate();return file
            except (OSError,ValueError,rio.errors.RasterioError):pass
            file.unlink(missing_ok=True);checksum.unlink(missing_ok=True)
        for attempt in range(4):
            try:
                if jp2:
                    native=file.with_suffix('.jp2');core.network(url,native,token,tick)
                    try:
                        from rasterio.shutil import copy as raster_copy
                        with rio.open(native) as src:require_space(cache,src.width*src.height*src.count*np.dtype(src.dtypes[0]).itemsize)
                        raster_copy(native,file,driver='GTiff',compress='deflate',tiled=True)
                    finally:native.unlink(missing_ok=True)
                else:core.network(url,file,token,tick)
                try:validate()
                except Exception:
                    file.unlink(missing_ok=True);checksum.unlink(missing_ok=True);raise
                tmp=checksum.with_suffix('.sha256.tmp');tmp.write_text(digest(file));tmp.replace(checksum);return file
            except InterruptedError:raise
            except Exception as ex:
                status=getattr(getattr(ex,'response',None),'status_code',0)
                if attempt==3 or status in (401,404) or (status==403 and core.NASA in url):raise
                wait=2**attempt
                if status==429:
                    try:wait=max(wait,min(30,int(ex.response.headers.get('Retry-After',wait))))
                    except (ValueError,TypeError):pass
                for _ in range(wait*5):
                    tick(0,0);time.sleep(.2)

def fetch(url,dest,token,tick):
    p=acquire(url,token,tick)
    if shutil.disk_usage(dest.parent).free<p.stat().st_size:raise OSError('Insufficient free disk space')
    temp=dest.with_name(dest.name+'.copying')
    try:
        with p.open('rb') as src,temp.open('wb') as out:
            while True:
                chunk=src.read(1024*1024)
                if not chunk:break
                out.write(chunk);tick(out.tell(),p.stat().st_size)
        temp.replace(dest)
    finally:temp.unlink(missing_ok=True)
def pull(bands,names,token,state):
    def one(n):
        gate(state);url=bands[n]
        def tick(size,total):
            gate(state);state.update(file=n,mb=round(size/1048576,1),size=round(total/1048576,1))
        return n,acquire(url,token,tick)
    with ThreadPoolExecutor(2) as pool:return dict(pool.map(one,names))

def sample(row,q,p,token):
    bands,_=core.files(row['raw'],q['sensor'])
    names=p['channels']
    if len(names)!=3 or not all(n in bands for n in names):raise ValueError('channels')
    files=pull(bands,set(names),token,{})
    a=core.region(q['area']);w,b,e,n=a.bounds
    ratio=max(.1,min(10,(e-w)*math.cos(math.radians((b+n)/2))/(n-b)))
    width,height=round(min(900,900*ratio)),round(min(900,900/ratio))
    t=rio.transform.from_bounds(w,b,e,n,width,height)
    inside=geometry_mask([mapping(a)],(height,width),t,invert=True)
    rgb=[];hist=[]
    for i,name in enumerate(names):
        arr=np.full(inside.shape,np.nan,'float32')
        with rio.open(files[name]) as d:
            idx=min(i+1,d.count) if d.count>1 and len(set(names))==1 else 1
            reproject(rio.band(d,idx),arr,dst_transform=t,dst_crs='EPSG:4326',dst_nodata=np.nan)
        valid=inside&np.isfinite(arr)
        if q['sensor']=='a':valid&=arr!=0
        if q.get('provider')=='hls':valid&=arr!=-9999
        v=arr[valid]
        if not v.size:raise ValueError('empty')
        lo,hi=np.percentile(v,[2,98])
        x=np.where(valid,np.clip((arr-lo)*255/max(float(hi-lo),1e-10),0,255),0).astype('uint8')
        hist.append(np.histogram(x[valid],bins=64,range=(0,256))[0].tolist());rgb.append(x)
    with MemoryFile() as mem:
        with mem.open(driver='PNG',width=width,height=height,count=3,dtype='uint8') as ds:ds.write(np.stack(rgb))
        return dict(image='data:image/png;base64,'+base64.b64encode(mem.read()).decode(),hist=hist)

def screening(q,rows,pool,dest,token,state):
    area=core.region(q['area']);k=q['sensor']
    crs,aff,inside=quality.grid(area);dest.mkdir(parents=True,exist_ok=True)
    import recovery
    plan=recovery.Recovery(q,rows,pool,area,crs,aff,inside,state)
    basic=not q.get('strict') and q.get('quality_level')!='balanced'
    balanced=q.get('quality_level')=='balanced'
    results=[];options=[]
    for i,row in enumerate(plan):
        gate(state);state.update(file=row['date'],done=i)
        r=dict(id=row['id'],date=row['date'],status='unverified',warnings=[],critical=[],catalog_pct=row['cover'])
        try:
            bands,_=core.files(row['raw'],k)
            if row['missing'] or not row['need']:raise ValueError('missing')
            needed=list(row['need'])
            if not basic:needed += [n for n in ('scl','qa_pixel','qa_radsat','Fmask') if n in bands and n not in needed]
            paths=pull(bands,needed,token,state)
            tests=multi.assess(paths,area,q,i+1,lambda:gate(state)) if not basic else []
            r['tests']=tests;r['check_mode']='basic_coverage' if basic else 'balanced' if balanced else 'strict'
            common=inside.copy();clear=inside.copy();seen=False
            for key,path in paths.items():
                gate(state)
                with rio.open(path) as d:
                    for idx in d.indexes:
                        x=np.empty(inside.shape,'float32')
                        reproject(rio.band(d,idx),x,dst_transform=aff,dst_crs=crs,dst_nodata=np.nan)
                        ok=np.isfinite(x);z=np.nan_to_num(x).astype('int32')
                        if key=='scl':
                            if not basic:clear&=ok&np.isin(z,[4,5,6,7])
                        elif key=='qa_pixel':
                            if not basic:clear&=ok&((z&63)==0)
                        elif key=='qa_radsat':
                            if not basic:clear&=(z==0)
                        elif key=='Fmask':
                            if not basic:clear&=ok&((z&31)==0)
                        elif key in {n for v in core.band_groups(dict(q,_sid=row['id'],_sr_only=('L2SR' in row['id'])),paths).values() for n in v} or (basic and not key.lower().startswith(('qa','scl','fmask','sza','saa','vza','vaa','aot','wvp','emis','emsd','atran','cdist','drad','urad','trad'))) or any(t['kind']=='Image' and t['band'].split(' #')[0]==key for t in tests):
                            seen=True
                            if q.get('provider')=='hls':ok&=x!=-9999
                            elif k!='mx':ok&=x!=0
                            common&=ok
            clear&=common
            r.update(common=round(float(common.sum()/inside.sum()*100),4),usable=round(float(clear.sum()/inside.sum()*100),4))
            for test in tests:
                if test['kind']!='Image':continue
                if test.get('levels')==1 or test.get('peak_pct',0)>6:r['critical'].append(test['band'])
                elif test['decision']!='screened':r['warnings'].append(test['band'])
            if r['critical']:r['status']='reject'
            elif seen and clear.any() and (balanced or not r['warnings']):
                r['status']='pass' if np.array_equal(clear,inside) else 'partial'
                options.append((row,clear,r));plan.accept(row,clear)
            elif r['warnings']:r['status']='review'
        except InterruptedError:raise
        except Exception as ex:r['warnings'].append(type(ex).__name__ + (' · HTTP '+str(ex.response.status_code) if getattr(ex,'response',None) is not None else ''))
        results.append(r);state['screen']=[{k:v for k,v in t.items() if k!='tests'} for t in results]
        core.write(dest/'Optical.json',results)
        state['done']=i+1
    selected=recovery.select(options,inside,plan.group)
    for i,best in enumerate(selected,1):
        best[2]['selected']=i
        with rio.open(dest/f'valid_{i}.tif','w',driver='GTiff',dtype='uint8',count=1,width=inside.shape[1],height=inside.shape[0],transform=aff,crs=crs,nodata=0,compress='deflate') as ds:ds.write(best[1].astype('uint8'),1)
    plan.finish(dest,selected)
    state['screen']=[{k:v for k,v in t.items() if k!='tests'} for t in results];core.write(dest/'Optical.json',results)
    state.update(done=len(results),total=len(results))
    checks=[t for res in results for t in res.get('tests',[])]
    if checks:
        multi.export(dest,checks);(dest/'BandChecks.xlsx').replace(dest/'Candidates.xlsx')
    if not selected:state.update(errors=1,issues=['No eligible scene with valid coverage · Optical.json']);return
    core.run(q,[x[0] for x in selected],dest,token,state)

def envi(folder,paths,row,q,state):
    mode=q.get('envi')
    if mode not in ('bsq','bil','bip'):return
    groups=defaultdict(list)
    for name,p in paths.items():
        if not p.exists() or name.lower().startswith(('qa','scl','fmask','sza','saa','vza','vaa','aot','wvp')):continue
        with rio.open(p) as d:
            no=multi.prefix(q['sensor'],name,row['id']).strip('_') or name
            family='thermal' if no in ('B10','B11','B12','B13','B14','B6') and ((q['sensor']=='a' and no!='B6') or name=='lwir11' or (q['sensor']=='l' and no in ('B10','B11'))) else 'image'
            key=(d.crs,d.transform,d.shape,d.dtypes[0],family,d.count if d.count>1 else 0)
            for idx in d.indexes:
                groups[key].append((no,name,idx,p))
    folder.mkdir(exist_ok=True,parents=True)
    for j,((crs,t,(h,w),dtype,family,_),entries) in enumerate(groups.items(),1):
        gate(state)
        entries.sort(key=lambda e:int(re.search('[0-9]+',e[0])[0]) if re.search('[0-9]+',e[0]) else 99)
        file=folder/f'{family}_{j}.{mode}'
        wave=[];fwhm=[];scales=[];offsets=[];labels=[]
        with rio.open(file,'w',driver='ENVI',interleave=mode,width=w,height=h,count=len(entries),crs=crs,transform=t,dtype=dtype) as out:
            for i,(no,name,idx,path) in enumerate(entries,1):
                asset=row['raw'].get('assets',{}).get(name,{})
                spec=(asset.get('eo:bands') or [{}])[0];rad=(asset.get('raster:bands') or [{}])[0]
                wave.append(spec.get('center_wavelength'));fwhm.append(spec.get('full_width_half_max'))
                with rio.open(path) as d:
                    labels.append(no+' '+name+(' '+str(idx) if d.count>1 else ''))
                    out.set_band_description(i,labels[-1])
                    scales.append(rad.get('scale',d.scales[idx-1]));offsets.append(rad.get('offset',d.offsets[idx-1]))
                    for _,win in d.block_windows(idx):
                        gate(state);out.write(d.read(idx,window=win),i,window=win)
            out.scales=scales;out.offsets=offsets
        with file.with_suffix('.hdr').open('a') as hdr:
            def add(n,v):hdr.write('\n'+n+' = {'+', '.join(map(str,v))+'}\n')
            if all(wave):hdr.write('\nwavelength units = Micrometers\n');add('wavelength',wave)
            if all(fwhm):add('fwhm',fwhm)
            color=[v[1] for v in entries]
            if len(entries)==3 and entries[0][1]=='visual':add('default bands',[1,2,3])
            elif all(c in color for c in ('red','green','blue')):add('default bands',[color.index(c)+1 for c in ('red','green','blue')])
            elif q['sensor']=='a' and 'B03N' in color and 'B02' in color and 'B01' in color:add('default bands',[color.index(c)+1 for c in ('B03N','B02','B01')])
        with rio.open(file) as test:
            if test.shape!=(h,w) or test.count!=len(entries):raise ValueError('ENVI')

def shapes(p):
    from shapely.ops import transform
    from shapely.geometry import Point
    from rasterio.warp import transform as project
    if p.get('type')=='utm':
        zone=int(p['zone'])
        if not 1<=zone<=60:raise ValueError('area')
        crs='EPSG:'+str((32700 if p.get('south') else 32600)+zone)
        x,y=project(crs,'EPSG:4326',[float(p['x'])],[float(p['y'])])
        return dict(lon=x[0],lat=y[0])
    a=core.region(p['area']);crs,_,_=utm(a)
    local=shape(transform_geom('EPSG:4326',crs,mapping(a)))
    if p.get('type')=='buffer':
        a2=local.buffer(float(p['meters']))
        return mapping(core.region(transform_geom(crs,'EPSG:4326',mapping(a2))))
    if p.get('type')=='shp':
        import shapefile,io
        from shapely.geometry.polygon import orient
        parts=list(local.geoms) if local.geom_type=='MultiPolygon' else [local]
        files={k:io.BytesIO() for k in ('shp','shx','dbf')}
        with shapefile.Writer(**files,shapeType=5) as w:
            w.field('id','N')
            for idx,g in enumerate(parts):
                poly=orient(g,sign=-1)
                w.poly([list(r.coords) for r in [poly.exterior,*poly.interiors]]);w.record(idx+1)
        data=io.BytesIO()
        with zipfile.ZipFile(data,'w') as z:
            for ext,b in files.items():z.writestr('AOI.'+ext,b.getvalue())
            z.writestr('AOI.prj',rio.crs.CRS.from_string(crs).to_wkt(version='WKT1_ESRI'))
        return dict(data=base64.b64encode(data.getvalue()).decode())
    import xml.etree.ElementTree as et
    kml=et.Element('kml',xmlns='http://www.opengis.net/kml/2.2')
    for g in list(a.geoms) if a.geom_type=='MultiPolygon' else [a]:
        poly=et.SubElement(et.SubElement(kml,'Placemark'),'Polygon')
        for i,r in enumerate([g.exterior,*g.interiors]):
            ring=et.SubElement(et.SubElement(poly,'innerBoundaryIs' if i else 'outerBoundaryIs'),'LinearRing')
            et.SubElement(ring,'coordinates').text=' '.join(f'{x},{y},0' for x,y,*_ in r.coords)
    return dict(data=base64.b64encode(et.tostring(kml)).decode())

def utm(a):
    x,y=a.centroid.coords[0][:2]
    return 'EPSG:'+str((32600 if y>=0 else 32700)+min(60,int((x+180)//6)+1)),x,y
