import re, json, math, csv
import numpy as np,rasterio as rio
from rasterio.features import geometry_mask
from rasterio.warp import transform_geom
from rasterio.vrt import WarpedVRT
from shapely.geometry import mapping
from pathlib import Path
import core

def hls(k,bb,t,ls,limit=100):
    if k=='l' and ls in ('5','6','7'):return []
    params=dict(short_name='HLSL30' if k=='l' else 'HLSS30',version='2.0',bounding_box=bb,temporal=','.join(t),page_size=100,sort_key='-start_date')
    if k=='l' and ls in ('8','9'):params['platform']='LANDSAT-'+ls
    params.pop('page_size',None)
    items=core.cmr_pages('https://cmr.earthdata.nasa.gov/search/granules.umm_json',params,limit,umm=True)
    features=[]
    for item in items:
        d=item['umm'];platform=d['Platforms'][0]['ShortName']
        if k=='l' and ls in ('8','9') and not platform.endswith(ls):continue
        pts=d['SpatialExtent']['HorizontalSpatialDomain']['Geometry']['GPolygons'][0]['Boundary']['Points']
        props={'datetime':d['TemporalExtent']['RangeDateTime']['BeginningDateTime'],'platform':platform,'eo:cloud_cover':next((a['Values'][0] for a in d.get('AdditionalAttributes',[]) if a['Name']=='CLOUD_COVERAGE'),None)}
        assets={}
        for v in d['RelatedUrls']:
            u=v['URL']
            if not u.startswith('https://'+core.NASA+'/lp-prod-protected/'):continue
            if u.endswith('.tif'):assets[u.split('.')[-2]]=dict(href=u)
            elif u.endswith(('.xml','.json','.txt')):assets[u.split('/')[-1]]=dict(href=u,roles=['metadata'])
        features.append(dict(id=d['GranuleUR'],geometry=dict(type='Polygon',coordinates=[[[p['Longitude'],p['Latitude']] for p in pts]]),properties=props,assets=assets,earthdata=item))
    return features

def prefix(k,n,sid):
    direct=re.fullmatch(r'(?:ST_)?B0?([0-9]+[AN]?)(?:_VCID_[12])?',str(n),re.I)
    if direct:return 'B'+direct[1].upper()+'_'
    keys={'s2':'coastal blue green red rededge1 rededge2 rededge3 nir nir09 cirrus swir16 swir22',
          'l':'blue green red nir08 swir16 thermal swir22' if str(sid).startswith(('LT','LE')) else 'coastal blue green red nir08 swir16 swir22 pan cirrus lwir11'}.get(k,'').split()
    if n=='nir08' and k=='s2':return 'B8A_'
    if n in ('lwir','lwir11','thermal') and str(sid).startswith(('LT','LE')):return 'B6_'
    if n in ('lwir','lwir11') and k=='l':return 'B10_'
    return 'B'+str(keys.index(n)+1)+'_' if n in keys else ''

def spectral_type(k,n,sid,provider=''):
    name=str(n or '').casefold()
    direct=re.search(r'(?i)(?:^|[^a-z0-9])(?:ST_|SR_)?B0*(\d{1,2})(?:[AN])?(?:_VCID_[12])?(?:$|[^a-z0-9])',name)
    number=int(direct.group(1)) if direct else None
    if name in ('pan','panchromatic') or number==8 and k=='l' and str(sid).startswith(('LE07','LC08','LC09')):
        return 'PAN'
    if name in ('cirrus',) or (number==9 and k=='l' and str(sid).startswith(('LC08','LC09'))) or (number==10 and k=='s2'):
        return 'CIRRUS'
    if name in ('water','water_vapor','wv') or (number==9 and k=='s2'):
        return 'WV'
    if k=='a':
        if number is not None:
            return 'VNIR' if number<=3 else 'SWIR' if number<=9 else 'TIR'
        if name.startswith('b0') and name[1:].isdigit():
            b=int(name[1:]);return 'VNIR' if b<=3 else 'SWIR' if b<=9 else 'TIR'
    if k=='l':
        if provider=='hls':
            if number is not None:
                if number<=5:return 'VNIR'
                if number<=7:return 'SWIR'
                if number==9:return 'CIRRUS'
                if number in (10,11):return 'TIR'
            if name in ('blue','green','red','nir','nir08','coastal'):return 'VNIR'
            if name in ('swir16','swir22','swir1','swir2'):return 'SWIR'
        if number is not None:
            if str(sid).startswith(('LC08','LC09')):
                if number<=5:return 'VNIR'
                if number<=7:return 'SWIR'
                if number==8:return 'PAN'
                if number==9:return 'CIRRUS'
                if number in (10,11):return 'TIR'
            elif str(sid).startswith(('LM01','LM02','LM03','LM04','LM05')):
                return 'VNIR' if number<=4 else 'UNKNOWN'
            else:
                if number<=4:return 'VNIR'
                if number in (5,7):return 'SWIR'
                if number==6:return 'TIR'
                if number==8:return 'PAN'
        if name in ('blue','green','red','nir','nir08','coastal'):return 'VNIR'
        if name in ('swir16','swir22','swir1','swir2'):return 'SWIR'
        if name in ('thermal','lwir','lwir11'):return 'TIR'
    if k=='s2':
        if number is not None:
            if number<=8:return 'VNIR'
            if number==9:return 'WV'
            if number==10:return 'CIRRUS'
            if number in (11,12):return 'SWIR'
        if name.startswith(('rededge','nir','blue','green','red','coastal')):return 'VNIR'
        if name in ('swir16','swir22'):return 'SWIR'
    if name in ('qa','qa_radsat','scl','fmask','acmask'):return 'QA'
    return 'UNKNOWN'

def filename(q,row,n,url):
    use_band=bool(q.get('prefix',True))
    use_type=bool(q.get('spectralTypePrefix',True))
    parts=[]
    if use_band:
        pre=prefix(q['sensor'],n,row['id'])
        if pre:parts.append(pre.rstrip('_'))
    if use_type:
        kind=spectral_type(q['sensor'],n,row.get('id',''),q.get('provider',''))
        if kind and kind!='UNKNOWN':parts.append(kind)
    native=__import__('cdse').filename(url)
    base=re.sub(r'[^A-Za-z0-9_.-]','_',native or url.split('?')[0].split('/')[-1])
    if base.lower().endswith('.jp2'):base=base[:-4]+'.tif'
    if not Path(base).suffix:base+='.tif'
    prefix_text='_'.join(parts)
    if prefix_text and not base.upper().startswith(prefix_text.upper()+'_'):
        return prefix_text+'_'+base
    return base


def assess(paths,area,q,scene,check):
    k=q['sensor'];tests=[];arr=[];names=[]
    level=q.get('quality_level','strict')
    # Native windows for periodic anomalies, co-registered sample for cross-band diagnostics
    ref=None
    for n,path in paths.items():
        if not path.exists():continue
        with rio.open(path) as d:
            if not d.crs:raise ValueError('crs')
            poly=transform_geom('EPSG:4326',d.crs,mapping(area))
            if ref is None:
                from rasterio.warp import transform_bounds
                w,b,e,t=transform_bounds('EPSG:4326',d.crs,*area.bounds)
                size=max(d.res[0],(e-w)/640,(t-b)/640)
                ref=dict(crs=d.crs,transform=rio.transform.from_origin(w,t,size,size),width=max(1,math.ceil((e-w)/size)),height=max(1,math.ceil((t-b)/size)))
                inside=geometry_mask([poly],(ref['height'],ref['width']),ref['transform'],invert=True)
            with WarpedVRT(d,**ref,add_alpha=True) as v:
                active=inside&(v.read(d.count+1)>0)
                for i in range(1,d.count+1):
                    check()
                    aux=n.lower().startswith(('qa','scl','fmask','sza','saa','vaa','vza','aot','wvp','emis','emsd','atran','cdist','drad','urad','trad'))
                    x=v.read(i).astype(float);ok=active&np.isfinite(x)
                    if not aux and k in ('a','s2','l') and q.get('provider')!='hls':ok&=x!=0
                    if q.get('provider')=='hls':ok&=x!=(255 if n=='Fmask' else -9999)
                    x[~ok]=np.nan;y=x[ok]
                    name=n if d.count==1 else n+' #'+str(i)
                    st=dict(scene=scene,band=name,kind='QA/aux' if aux else 'Radar' if k=='s1' else 'Image',sample=int(y.size),valid_pct=round(100*int(ok.sum())/max(1,int(inside.sum())),3),decision='unverified')
                    tests.append(st)
                    if not y.size:continue
                    st.update(min=float(y.min()),max=float(y.max()),sd=round(float(y.std()),4),levels=len(np.unique(y)))
                    if aux:
                        st['decision']='auxiliary'
                        if n in ('Fmask','qa_pixel','scl'):
                            cloud=np.isin(y,[8,9,10]) if n=='scl' else (y.astype(int)&(7 if n=='Fmask' else 14))!=0
                            st['cloud_pct']=round(float(cloud.mean()*100),2)
                        if n=='qa_radsat':st['flags_pct']=round(float((y!=0).mean()*100),2)
                        continue
                    if d.dtypes[i-1]=='uint8':st['at255_pct']=round(float((y==255).mean()*100),3)
                    if level!='strict':
                        if y.size>=16:st['decision']='review' if st['levels']<2 or st.get('at255_pct',0)>5 else 'screened'
                        st['check_level']='sample_statistics'
                        continue
                    arr.append(x);names.append(name)
                    if y.size<256:continue
                    tiles=[];ys,xs=np.where(ok)
                    seen=set()
                    for j in np.linspace(0,len(xs)-1,48,dtype=int):
                        px,py=ref['transform']*(xs[j]+.5,ys[j]+.5);r,c=d.index(px,py)
                        if (r,c) in seen or r<16 or c<16 or r+16>d.height or c+16>d.width:continue
                        seen.add((r,c));win=rio.windows.Window(c-16,r-16,32,32)
                        if geometry_mask([poly],(32,32),d.window_transform(win)).any():continue
                        u=d.read(i,window=win,masked=True)
                        if np.ma.getmaskarray(u).any() or not np.isfinite(u).all() or (k=='a' and (u==0).any()):continue
                        tiles.append(np.asarray(u,dtype=float))
                        if len(tiles)==20:break
                    st['windows']=len(tiles)
                    if len(tiles)<4:continue
                    z=np.stack(tiles);z-=z.mean((1,2),keepdims=True)
                    h=np.hanning(32);f=np.fft.fftfreq(32)*32
                    p=abs(np.fft.fft2(z*h[:,None]*h))**2*(np.hypot(f[:,None],f)>5)
                    p/=np.maximum(p.sum((1,2),keepdims=True),1e-14)
                    peak=float(np.median(p,0).max()*100)
                    st.update(peak_pct=round(peak,3),local_sd=round(float(np.median(z.std((1,2)))),3),decision='review' if peak>3 or y.std()==0 or st.get('at255_pct',0)>5 else 'screened')
    if arr:
        valid=np.isfinite(arr).all(0)
        for st in tests:st['common_pct']=round(100*int(valid.sum())/max(1,int(inside.sum())),3)
        for j in range(1,len(arr)):
            a,b=arr[j-1:j+1];m=np.isfinite(a)&np.isfinite(b)
            s=next(t for t in tests if t['band']==names[j]);s['reference']=names[j-1]
            if m.sum()<64:continue
            def corr(u,v):
                if u.size>32 and u.std() and v.std():return round(float(np.corrcoef(u,v)[0,1]),4)
            s['r']=corr(a[m],b[m]);g=m[:,1:]&m[:,:-1]
            s['gradient_r']=corr(np.diff(a)[g],np.diff(b)[g])
            if k!='s1' and abs(s['r'] or 0)<.15 and abs(s['gradient_r'] or 0)<.15 and s['decision']=='screened':s['decision']='review'
            if m.sum()>512:
                z=np.fft.fft2(np.where(m,a-a[m].mean(),0))*np.conj(np.fft.fft2(np.where(m,b-b[m].mean(),0)))
                ph=np.fft.ifft2(z/np.maximum(abs(z),1e-8)).real
                shift=np.unravel_index(ph.argmax(),ph.shape)
                s['shift_sample_px']=str([int(v if v<=l/2 else v-l) for v,l in zip(shift,ph.shape)])
    return tests

def export(folder,tests):
    import xlsxwriter
    fields=list(dict.fromkeys(k for t in tests for k in t))
    with xlsxwriter.Workbook(str(folder/'BandChecks.xlsx'),{'strings_to_formulas':False,'strings_to_urls':False}) as book:
        ws=book.add_worksheet('Band checks');ws.freeze_panes(1,2)
        ws.write_row(0,0,fields,book.add_format({'bold':True,'bg_color':'#07554F','font_color':'white'}))
        ws.set_column(0,len(fields),18)
        for i,row in enumerate(tests,1):ws.write_row(i,0,[row.get(k) for k in fields])
        ws.autofilter(0,0,len(tests),len(fields)-1)

def local(src,area,dest,state,k):
    from shapely.geometry import box
    from rasterio.warp import transform_bounds
    paths={}
    for path in sorted(src.iterdir()):
        if path.suffix.lower() not in ('.tif','.tiff') or path.stem.endswith('_source'):continue
        name=path.stem
        aux=re.search(r'(qa_radsat|qa_pixel|Fmask|SCL|qa_aerosol|SAA|SZA|VAA|VZA)$',name,re.I)
        if aux:name={'fmask':'Fmask'}.get(aux[1].lower(),aux[1].lower())
        paths[name]=path
    if not paths:raise ValueError('GeoTIFF')
    if area is None:
        with rio.open(next(iter(paths.values()))) as d:area=box(*transform_bounds(d.crs,'EPSG:4326',*d.bounds))
    dest.mkdir(parents=True,exist_ok=True)
    tests=assess(paths,area,dict(sensor=k,provider='hls' if k=='hls' else ''),1,lambda:None)
    export(dest,tests);core.write(dest/'BandChecks.json',tests)
    state.update(done=1,bandSummary={key:sum(t['decision']==key for t in tests) for key in ['screened','unverified','review']})
