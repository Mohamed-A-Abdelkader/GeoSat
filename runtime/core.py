import multi
from safety113 import require_space, raster_validate
import base64,datetime as dt,io,json,math,os,re,shutil,zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse
import requests, shapefile, numpy as np, rasterio as rio
from rasterio.warp import transform_geom,transform_bounds
from rasterio.vrt import WarpedVRT
from rasterio.features import geometry_mask
from shapely.geometry import shape,Polygon,mapping
from shapely.ops import unary_union

PC='https://planetarycomputer.microsoft.com/api'
EARTH='https://earth-search.aws.element84.com/v1'
COL={'s2':'sentinel-2-l2a','l':'landsat-c2-l2','s1':'sentinel-1-rtc'}
NASA='data.lpdaac.earthdatacloud.nasa.gov'
CATALOG_MAX=50000
CLOUD_MAX=30
ASTER_PRODUCTS={'AST_L1T':('vnir','swir','tir'),'AST_07XT':('vnir','swir'),'AST_07':('vnir','swir'),'AST_09T':('tir',),'AST_05':('tir',),'AST_09':('vnir','swir'),'AST_09XT':('vnir','swir')}
OPEN_HOSTS=('sentinel-cogs.s3.us-west-2.amazonaws.com','sentinel-s2-l2a.s3.eu-central-1.amazonaws.com','e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com','e84-earth-search-sentinel-data.s3.amazonaws.com')
def write(p,obj):
    import tempfile
    p=Path(p)
    fd,name=tempfile.mkstemp(prefix=p.name+'.',suffix='.tmp',dir=p.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf8') as f:json.dump(obj,f,indent=2,ensure_ascii=False)
        os.replace(name,p)
    finally:Path(name).unlink(missing_ok=True)

def region(g):
    if g['type']=='FeatureCollection': return unary_union([region(x) for x in g['features']])
    if g['type']=='Feature':return region(g['geometry'])
    a=shape(g)
    if a.geom_type not in ['Polygon','MultiPolygon'] or not a.is_valid or a.area<=0:raise ValueError('area')
    w,s,e,n=a.bounds
    if w< -180 or e>180 or s< -85 or n>85 or e-w>180:raise ValueError('area')
    return a

def load_area(name,data):
    b=base64.b64decode(data)
    ext=name.lower().split('.')[-1]
    if ext in ('kmz','zip'):
        z=zipfile.ZipFile(io.BytesIO(b))
        if sum(f.file_size for f in z.infolist())>30000000:raise ValueError('area')
        names={n.lower():n for n in z.namelist()}
        if ext=='zip':
            n=next(n for n in names if n.endswith('.shp'))
            sh=shapefile.Reader(shp=io.BytesIO(z.read(names[n])))
            g=mapping(unary_union([shape(x.__geo_interface__) for x in sh.shapes()]))
            if n[:-3]+'prj' in names:g=transform_geom(z.read(names[n[:-3]+'prj']).decode(),'EPSG:4326',g)
            return mapping(region(g))
        b=z.read(names[next(k for k in names if k.endswith('.kml'))])
    if ext in ('kml','kmz'):
        def ring(x):return [tuple(map(float,t.split(',')[:2])) for t in x.find('.//{*}coordinates').text.split()]
        g=mapping(unary_union([Polygon(ring(x.find('{*}outerBoundaryIs')),[ring(i) for i in x.findall('{*}innerBoundaryIs')]) for x in ET.fromstring(b).iterfind('.//{*}Polygon')]))
    else:g=json.loads(b.decode('utf-8-sig'))
    return mapping(region(g))

def getjson(url,**params):
    r=requests.get(url,params=params,timeout=45)
    r.raise_for_status()
    return r.json()

def cmr_pages(url,params,limit,umm=False):
    data=[];seen=set()
    fingerprints=set()
    for page in range(1,min(CATALOG_MAX,limit*2+1)+1):
        j=getjson(url,**dict(params,page_num=page,page_size=min(100,limit)))
        batch=j['items'] if umm else j['feed']['entry']
        if not batch:break
        fingerprint=tuple(str(f.get('meta',{}).get('concept-id') if umm else f.get('id')) for f in batch)
        if fingerprint in fingerprints:break
        fingerprints.add(fingerprint)
        for f in batch:
            ident=f.get('meta',{}).get('concept-id') if umm else f.get('id')
            if ident and ident in seen:continue
            if ident:seen.add(ident)
            data.append(f)
        if len(data)>=limit:break
    return data[:limit]

def stac_pages(endpoint,params,limit):
    from urllib.parse import urljoin
    url=endpoint+'/search'; data=[];seen=set(); method='GET'; body=None
    continuations=set()
    for _ in range(min(CATALOG_MAX,limit*2+1)):
        fingerprint=(url,method,json.dumps(params if method=="GET" else body,sort_keys=True))
        if fingerprint in continuations:break
        continuations.add(fingerprint)
        if method=='GET':r=requests.get(url,params=params,timeout=45)
        else:r=requests.post(url,json=body,timeout=45)
        r.raise_for_status();j=r.json()
        for f in j['features']:
            if f['id'] not in seen:seen.add(f['id']);data.append(f)
        if len(data)>=limit:break
        link=next((v for v in j.get('links',[]) if v.get('rel')=='next'),None)
        if not link:break
        url=urljoin(url,link['href'])
        if urlparse(url).scheme!='https' or urlparse(url).netloc!=urlparse(endpoint).netloc:raise ValueError('pagination host')
        method=link.get('method','GET').upper();params={}
        if method not in ('GET','POST'):raise ValueError('pagination method')
        body=link.get('body',{})
    return data[:limit]

def _landsat_asset_band(asset_key, asset, href, feature):
    """Resolve a Landsat raster asset to its canonical product band name."""
    path = urlparse(str(href or '')).path
    key = str(asset_key or '')
    title = str((asset or {}).get('title') or '') if isinstance(asset, dict) else ''
    combined = ' '.join((Path(path).name, key, title))
    # Product filenames are the most reliable source, including split ETM+
    # thermal channels and Collection 2 surface-temperature products.
    match = re.search(r'(?<![A-Z0-9])((?:ST|SR)_?B\d{1,2}(?:_VCID_[12])?|B\d{1,2}(?:_VCID_[12])?)(?![A-Z0-9])', combined, re.I)
    if match:
        name = match.group(1).upper().replace('STB', 'ST_B').replace('SRB', 'SR_B')
        return name[3:] if name.startswith('SR_') else name

    # Some STAC providers expose descriptive COG asset keys rather than
    # Landsat product filenames. Map only unambiguous OLI/TIRS and TM aliases.
    normalized = re.sub(r'[^a-z0-9]+', '', key.casefold())
    props = feature.get('properties') or {}
    platform = re.sub(r'[^a-z0-9]+', '', str(props.get('platform') or '').casefold())
    item_id = str(feature.get('id') or '').upper()
    l8_or_l9 = ('landsat8' in platform or 'landsat9' in platform or item_id.startswith(('LC08', 'LC09')))
    l7 = ('landsat7' in platform or item_id.startswith('LE07'))
    old_tm = any(token in platform for token in ('landsat4','landsat5')) or item_id.startswith(('LT04','LT05'))
    thermal6 = 'B6_VCID_1' if l7 else 'B6'
    thermal6b = 'B6_VCID_2' if l7 else 'B6'
    aliases = {
        'coastal': 'B1', 'coastalband': 'B1', 'blue': 'B2' if l8_or_l9 else 'B1',
        'green': 'B3' if l8_or_l9 else 'B2', 'red': 'B4' if l8_or_l9 else 'B3',
        'nir': 'B5' if l8_or_l9 else 'B4', 'nir08': 'B5' if l8_or_l9 else 'B4',
        'swir16': 'B6' if l8_or_l9 else 'B5', 'swir1': 'B6' if l8_or_l9 else 'B5',
        'swir22': 'B7' if l8_or_l9 else 'B7', 'swir2': 'B7',
        'pan': 'B8', 'panchromatic': 'B8', 'cirrus': 'B9',
        'lwir11': 'B10' if l8_or_l9 else thermal6, 'thermal1': 'B10' if l8_or_l9 else thermal6,
        'lwir12': 'B11' if l8_or_l9 else thermal6b, 'thermal2': 'B11' if l8_or_l9 else thermal6b,
        'lwirvcid1': 'B6_VCID_1' if l7 else ('B10' if l8_or_l9 else 'B6'),
        'lwirvcid2': 'B6_VCID_2' if l7 else ('B11' if l8_or_l9 else 'B6'),
        'thermalvcid1': 'B6_VCID_1' if l7 else ('B10' if l8_or_l9 else 'B6'),
        'thermalvcid2': 'B6_VCID_2' if l7 else ('B11' if l8_or_l9 else 'B6'),
    }
    if normalized in aliases:
        return aliases[normalized]
    if normalized in ('lwir', 'thermal'):
        if l7: return 'B6_VCID_1'
        if l8_or_l9: return 'B10'
        return 'B6'
    if normalized in ('stb6', 'stb10'):
        return normalized.upper().replace('STB', 'ST_B')
    if normalized.startswith('qa') or normalized in ('mtl', 'ang', 'thumbnail', 'visual'):
        return key
    return None


def files(f,k):
    bands,meta={},{}
    if k=='mx':
        bands={n:v['href'] for n,v in f['assets'].items() if n in ('visual','ms_analytic','pan_analytic')}
        meta['original']=f['source_url']
    elif k=='a':
        for v in f['links']:
            u=v['href']
            if not u.startswith('https://'+NASA+'/lp-prod-protected/'):continue
            m=re.search(r'_(?:B|Band)_?(\d{1,2})([NB]?)\.tiff?$',urlparse(u).path,re.I)
            if m:
                num=int(m[1]);suffix=m[2].upper() or ('N' if num==3 else '')
                if 1<=num<=14:bands[f'B{num:02d}{suffix}']=u
            elif u.lower().endswith(('.xml','.json','.txt','.met')):meta['ASTER_'+str(len(meta))]=u
    else:
        for key,v in f['assets'].items():
            if not isinstance(v,dict): continue
            u=v.get('href','')
            if 'cdse' in f:
                if 'metadata' in v.get('roles',[]):meta[key]=u
                elif v.get('filename','').lower().endswith('.jp2'):bands[key]=u
                continue
            if 'metadata' in v.get('roles',[]) or (k=='l' and re.search(r'_(?:MTL|ANG)\.(?:txt|xml|json)$',urlparse(u).path,re.I)):
                meta[key]=u.replace('s3://sentinel-s2-l2a/','https://sentinel-s2-l2a.s3.eu-central-1.amazonaws.com/')
                continue
            if not (u.startswith('https://') and urlparse(u).path.lower().endswith(('.tif','.tiff'))):
                continue
            if k=='l' and 'earthdata' not in f:
                canonical=_landsat_asset_band(key,v,u,f)
                if canonical: bands[canonical]=u
                continue
            if k=='s2' and 'earthdata' not in f:
                key=dict(B01='coastal',B02='blue',B03='green',B04='red',B05='rededge1',B06='rededge2',B07='rededge3',B08='nir',B8A='nir08',B09='nir09',B10='cirrus',B11='swir16',B12='swir22',SCL='scl').get(key,key)
            bands[key]=u
    if k=='s2' and 'product_metadata' in meta and 'sentinel-s2-l2a.s3.eu-central-1.amazonaws.com' in meta['product_metadata']:
        product=f['properties'].get('s2:product_uri','').removesuffix('.SAFE')
        if re.fullmatch(r'S2[A-Z]_MSIL2A_\d{8}T[0-9A-Z_]+',product):
            y,m,d=product[11:15],int(product[15:17]),int(product[17:19])
            meta['product_metadata']=f'https://sentinel-s2-l2a.s3.eu-central-1.amazonaws.com/products/{y}/{m}/{d}/{product}/metadata.xml'
    return bands,meta

def band_groups(q,available):
    k=q['sensor'];product=q.get('product','');a=set(available)
    if k=='a':
        result={'vnir':['B01','B02','B03N'],'swir':[f'B{i:02d}' for i in range(4,10)],'tir':[f'B{i:02d}' for i in range(10,15)]}
        return {g:v for g,v in result.items() if g in ASTER_PRODUCTS.get(product,ASTER_PRODUCTS['AST_L1T'])}
    if q.get('provider')=='hls':
        return {'vnir':['B01','B02','B03','B04']+(['B05'] if k=='l' else ['B08','B8A']), 'swir':['B06','B07'] if k=='l' else ['B11','B12'], **({'tir':['B10','B11'],'cirrus':['B09']} if k=='l' else {'rededge':['B05','B06','B07'],'water':['B09'],'cirrus':['B10']})}
    if k=='s2':return {'vnir':['blue','green','red','nir','coastal',next((n for n in ('nir08','nir narrow','nir_narrow','nir08a') if n in a),'nir08')], 'rededge':['rededge1','rededge2','rededge3'],'water':['nir09'],'swir':['swir16','swir22'],**({'cirrus':['cirrus']} if product=='l1c' else {})}
    if k=='l':
        mission=str(q.get('ls','any')); sid=q.get('_sid',''); product=q.get('product','l2')
        if product=='mss' or sid.startswith('LM'):
            if sid.startswith(('LM04','LM05')) or mission in ('4','5'):return {'vnir':['B1','B2','B3','B4']}
            return {'vnir':['B4','B5','B6','B7']}
        old=sid.startswith(('LT','LE')) or mission in ('4','5','7')
        if old:
            groups={'vnir':['B1','B2','B3','B4'],'swir':['B5','B7']}
            if product=='l1':
                groups['tir']=['B6_VCID_1','B6_VCID_2'] if sid.startswith('LE') or mission=='7' else ['B6']
                if sid.startswith('LE') or mission=='7':groups['pan']=['B8']
            elif not q.get('_sr_only'):groups['tir']=['ST_B6']
            return groups
        groups={'vnir':['B1','B2','B3','B4','B5'],'swir':['B6','B7']}
        if product=='l1':groups.update(pan=['B8'],cirrus=['B9'],tir=['B10','B11'])
        elif not q.get('_sr_only'):groups['tir']=['ST_B10']
        return groups
    return {'all':sorted(n for n in a if n.lower() in ('vv','vh','hh','hv'))}

def wanted(k,mode,available,q=None):
    q=q or {'sensor':k}
    if mode=='meta':return []
    if mode=='visual':return ['visual']
    groups=band_groups(q,available)
    if mode=='all' or k=='s1':names=list(dict.fromkeys(n for v in groups.values() for n in v))
    elif mode=='groups':names=list(dict.fromkeys(n for g in q.get('groups',[]) for n in groups.get(g,[])))
    else: names=list(dict.fromkeys(n for g in (['vnir','swir'] if mode=='geo' else ['vnir']) for n in groups.get(g,[])))
    if q.get('aux'):names.extend(n for n in sorted(available) if n not in names and n not in {x for v in groups.values() for x in v} and n!='visual')
    return names

def wants_swir(q):
    return q.get('sensor')=='a' and 'swir' in ASTER_PRODUCTS.get(q.get('product'),ASTER_PRODUCTS['AST_L1T']) and (q.get('mode') in ('geo','all') or q.get('mode')=='groups' and 'swir' in q.get('groups',[]))

def search(q, include_diagnostics=False):
    a=region(q['area'])
    k=q['sensor']
    start,end=[dt.date.fromisoformat(q[i]).isoformat() for i in ('start','end')]
    if end<start:raise ValueError('date')
    bb=','.join(str(round(x,7)) for x in a.bounds)
    t=start+'T00:00:00Z',end+'T23:59:59Z'
    ls=str(q.get('ls','any'))
    hls=q.get('provider')=='hls'
    if k=='l' and ls=='6':
        empty_diag={'source':q.get('provider'),'catalogCandidates':0,'returned':0,'reason':'Landsat 6 did not reach operational orbit'}
        return ([],0,empty_diag) if include_diagnostics else ([],0)
    limit=max(1,min(CATALOG_MAX,int(q.get('limit',50))))
    q['cloud']=max(0,min(CLOUD_MAX,int(q.get('cloud',10))))
    product=q.get('product','AST_L1T' if k=='a' else '')
    usgs_diag={}
    if hls:data=multi.hls(k,bb,t,ls,limit)
    elif k=='mx':raise ValueError('Retired source: choose Sentinel-2 RGB')
    elif k=='a':
        data=cmr_pages('https://cmr.earthdata.nasa.gov/search/granules.json',dict(short_name=product if product in ASTER_PRODUCTS else 'AST_L1T',version='004',bounding_box=bb,temporal=','.join(t),sort_key='-start_date'),limit)
    elif k=='s2' and q.get('provider')=='cdse':
        import cdse
        data=cdse.search(q,bb,t,limit)
    elif k=='l' and q.get('provider')=='usgs':
        import usgs
        data=usgs.search(bb,t,limit,ls,product=product,intersects=mapping(a))
        usgs_diag=getattr(data,'diagnostics',{}) or {}
    else:
        endpoint=EARTH if k=='s2' and q.get('provider')!='pc' else PC+'/stac/v1'
        collection='sentinel-2-c1-l2a' if k=='s2' and product=='c1' and q.get('provider')=='aws' else 'landsat-c2-l1' if k=='l' and product=='mss' else COL[k]
        data=stac_pages(endpoint,dict(collections=collection,bbox=bb,datetime='/'.join(t),limit=min(100,limit),**({'query':json.dumps({'platform':{'eq':'landsat-'+ls}})} if k=='l' and ls!='any' else {})),limit)

    diagnostics={
        'source':q.get('provider') or ('NASA CMR' if k=='a' else 'catalog'),
        'collection':usgs_diag.get('collection'),
        'catalogCandidates':usgs_diag.get('catalogMatched',len(data)),
        'sourceItemsReturned':len(data),
        'missionCandidates':usgs_diag.get('missionMatched',len(data)),
        'pagesRead':usgs_diag.get('pagesRead'),
        'missionFiltered':0,'productFiltered':0,'missingGeometry':0,'outsideAOI':0,
        'missingDate':0,'cloudFiltered':0,'missingBandScenes':0,'returned':0,
        'candidateCapReached':bool(usgs_diag.get('candidateCapReached')),
    }
    from hyper_review import spherical_area
    area_m2=spherical_area(a)
    result=[]
    for f in data:
        if not isinstance(f,dict):continue
        props=f.get('properties') or {}
        if k=='a':
            sid=str(f.get('title') or f.get('id') or '')
            date_raw=f.get('time_start') or f.get('start_time') or f.get('datetime')
            try:
                pts=list(map(float,f['polygons'][0][0].split()))
                foot=Polygon(zip(pts[1::2],pts[::2])).buffer(0)
            except Exception:
                diagnostics['missingGeometry']+=1
                continue
            cloud_raw=f.get('cloud_cover')
        else:
            sid=str(props.get('landsat:product_id') or props.get('landsat:scene_id') or f.get('id') or '')
            date_raw=(props.get('datetime') or props.get('start_datetime') or props.get('landsat:scene_center_time')
                      or props.get('date_acquired') or props.get('time_start') or f.get('datetime') or f.get('time_start'))
            geom=f.get('geometry')
            try:
                if geom:foot=shape(geom).buffer(0)
                elif f.get('bbox') and len(f['bbox'])>=4:foot=box(*map(float,f['bbox'][:4]))
                else:raise ValueError('missing geometry')
                if foot.is_empty or not foot.is_valid or foot.area<=0:raise ValueError('invalid geometry')
            except Exception:
                diagnostics['missingGeometry']+=1
                continue
            cloud_raw=props.get('eo:cloud_cover',props.get('cloud_cover',f.get('cloud_cover')))
        if not date_raw:
            diagnostics['missingDate']+=1
            continue
        date=str(date_raw)[:10]
        try:dt.date.fromisoformat(date)
        except (TypeError,ValueError):
            diagnostics['missingDate']+=1
            continue
        part=foot.intersection(a)
        if part.is_empty or part.area<=0:
            diagnostics['outsideAOI']+=1
            continue
        if k=='l' and ls!='any':
            import usgs as _usgs
            if not _usgs.matches_mission(f,ls,product):
                diagnostics['missionFiltered']+=1
                continue
        cover=max(0,min(100,100*spherical_area(part)/area_m2))
        try:cloud=float(cloud_raw) if cloud_raw is not None and 0<=float(cloud_raw)<=100 else None
        except (TypeError,ValueError):cloud=None
        if k!='s1' and cloud is not None and cloud>int(q['cloud']):
            diagnostics['cloudFiltered']+=1
            continue
        bands,meta=files(f,k)
        need=wanted(k,q['mode'],bands,dict(q,_sid=sid,_sr_only=('L2SR' in sid)))
        if k=='l' and not hls:
            if product=='mss' and not sid.upper().startswith('LM'):
                diagnostics['productFiltered']+=1
                continue
            if product!='mss' and sid.upper().startswith('LM'):
                diagnostics['productFiltered']+=1
                continue
        if k=='s2' and q['mode']=='visual':need=['visual']
        if hls and q['mode'] in ('geo','rgb'):
            need=['B02','B03','B04','Fmask']
            if q['mode']=='geo':need+=['B05','B06','B07'] if k=='l' else ['B8A','B11','B12']
        missing=sorted(set(need)-bands.keys())
        unavailable_groups=[]
        if k=='l' and q['mode']=='groups':
            resolved_groups=band_groups(dict(q,_sid=sid,_sr_only=('L2SR' in sid)),bands)
            unavailable_groups=[g for g in q.get('groups',[]) if g not in resolved_groups]
            missing.extend('group:'+g for g in unavailable_groups)
        if q['mode']!='meta' and not need:missing.append('No supported bands for this product/selection')
        if missing:diagnostics['missingBandScenes']+=1
        flags=[]
        if unavailable_groups:flags.append('Not available on this mission: '+', '.join(unavailable_groups))
        if k=='s2' and f.get('properties',{}).get('geosat:node_error'):flags.append('SAFE node listing unavailable')
        if k=='a' and wants_swir(q) and date>='2008-04-01':flags.append('SWIR')
        if sid.startswith('LE07') and date>='2003-05-31':flags.append('SLC-off')
        if hls:flags.append(str(props.get('platform') or 'Landsat')+' HLS 30m')
        if sid.endswith('_T2'):flags.append('Tier 2')
        if k=='s2' and (props.get('s2:saturated_defective_pixel_percentage') or 0)>0:flags.append('saturation')
        if cloud is None and k!='s1':flags.append('cloud?')
        if k=='l' and ls!='any':
            platform_norm=re.sub(r'[^a-z0-9]','',str(props.get('platform') or '').casefold())
            known_platform=platform_norm.startswith('landsat') and any(str(n) in platform_norm for n in range(1,10))
            known_id=bool(re.match(r'^(?:LC0[89]|LE07|LT0[45]|LM0[1-5])',sid.upper()))
            if not known_platform and not known_id:
                flags.append('mission metadata unknown')
        score=100-0.55*((cloud if cloud is not None else 50) if k!='s1' else 0)-.25*(100-cover)-min(20,5*len(missing))-sum({'SLC-off':15,'Tier 2':8,'saturation':3,'SWIR':15 if wants_swir(q) else 0}.get(i,0) for i in flags)
        result.append(dict(gsd=props.get('gsd') if k=='mx' else None,id=str(f.get('id') or sid),date=date,cover=round(cover,3),cloud=round(cloud,2) if cloud is not None else None,score=max(0,round(score,2)),flags=flags,missing=missing,bands=list(bands),need=need,foot=mapping(foot),raw=f,auto=False))
        diagnostics['returned']+=1
    result.sort(key=lambda r:(r['score'],-(r['cloud'] if r['cloud'] is not None else 101),r['date']),reverse=True)
    left=a
    for _ in range(12):
        options=[r for r in result if not r['auto'] and not r['missing'] and (r['need'] or q['mode']=='meta') and not ('SWIR' in r['flags'] and wants_swir(q))]
        if not options:break
        best=max(options,key=lambda r:spherical_area(shape(r['foot']).intersection(left))*(r['score']+20))
        new=left.difference(shape(best['foot']))
        if spherical_area(left)-spherical_area(new)<area_m2*1e-6:break
        best['auto']=True;left=new
        if spherical_area(left)<area_m2*1e-6:break
    count=len(data)
    if include_diagnostics:return result,count,diagnostics
    return result,count

def fetch(url,dest,token,tick):
    import edition
    edition.fetch(url,dest,token,tick)
def network(url,dest,token,tick):
    import edition
    host=urlparse(url).hostname or ''
    if urlparse(url).scheme!='https':raise ValueError('url')
    headers={}
    if host=='download.dataspace.copernicus.eu':
        import cdse
        try:edition.transfer(url,dest,cdse.headers(),tick)
        except requests.HTTPError as ex:
            if ex.response is None or ex.response.status_code!=401:raise
            cdse.invalidate();edition.transfer(url,dest,cdse.headers(),tick)
        return
    if host=='landsatlook.usgs.gov':
        import usgs
        try:
            with usgs.session(url) as client:edition.transfer(url,dest,headers,tick,session=client)
        except (requests.HTTPError,ValueError) as ex:
            if isinstance(ex,requests.HTTPError) and (ex.response is None or ex.response.status_code not in (401,403)):raise
            if isinstance(ex,ValueError) and str(ex)!='login':raise
            usgs.invalidate()
            with usgs.session(url) as client:edition.transfer(url,dest,headers,tick,session=client)
        return
    if host.endswith('.blob.core.windows.net'):
        signed=getjson(PC+'/sas/v1/sign',href=url)['href']
        if signed.split('?')[0]!=url:raise ValueError('sign')
        url=signed
    elif host==NASA:
        if not token:raise ValueError('NASA')
        headers['Authorization']='Bearer '+token
    elif host not in OPEN_HOSTS:raise ValueError('host')
    if not url.startswith('https://'):raise ValueError('url')
    edition.transfer(url,dest,headers,tick)

def mosaic(paths,area,out,band,check,full=False):
    # Stage both related rasters on the destination volume. Existing outputs
    # remain untouched if processing is cancelled or raises before publication.
    import tempfile
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".mosaic-",dir=out) as td:
        stage=Path(td)
        result=_mosaic_stage(paths,area,out,stage,band,check,full)
        check()
        names=[band+".tif",band+"_source.tif"]
        for name in names:
            with rio.open(stage/name) as ds:
                if not ds.crs or not ds.count:raise ValueError("invalid merged raster")
                ds.read(1,window=rio.windows.Window(0,0,1,1))
        # Backup previous related outputs, and restore them if a rename fails.
        # The internal mask is written inside the TIFF (no half-published .msk).
        backups={};published=[]
        try:
            for name in names+[band+".tif.msk"]:
                target=out/name
                if target.exists():
                    backup=stage/(name+".previous");os.replace(target,backup);backups[target]=backup
            for name in names:
                target=out/name;os.replace(stage/name,target);published.append(target)
        except BaseException:
            for target in published:target.unlink(missing_ok=True)
            for target,backup in backups.items():os.replace(backup,target)
            raise
        return result

def _mosaic_stage(paths,area,out,stage,band,check,full=False):
    from contextlib import ExitStack
    with ExitStack() as stack:
        sources=[stack.enter_context(rio.open(p)) for p in paths]
        first=sources[0];crs=first.crs
        x,y=first.res
        if any((s.dtypes,s.count,s.scales,s.offsets)!=(first.dtypes,first.count,first.scales,first.offsets) for s in sources):raise ValueError('incompatible')
        w,b,e,n=transform_bounds('EPSG:4326',crs,*area.bounds)
        if full:
            bounds=[transform_bounds(d.crs,crs,*d.bounds) for d in sources]
            w,b,e,n=min(v[0] for v in bounds),min(v[1] for v in bounds),max(v[2] for v in bounds),max(v[3] for v in bounds)
        w=math.floor(w/x)*x;n=math.ceil(n/y)*y
        width,height=math.ceil((e-w)/x),math.ceil((n-b)/y)
        if width*height>600000000:raise ValueError('size')
        aff=rio.transform.from_origin(w,n,x,y)
        grid=dict(crs=crs,transform=aff,width=width,height=height)
        poly=transform_geom('EPSG:4326',crs,mapping(area))
        vrts=[stack.enter_context(WarpedVRT(s,**grid,add_alpha=True)) for s in sources]
        masks=[]
        for i in range(len(paths)):
            mp=out.parent/f'valid_{i+1}.tif'
            masks.append(stack.enter_context(WarpedVRT(stack.enter_context(rio.open(mp)),**grid,src_nodata=0,nodata=0)) if mp.exists() and not full else None)
        opts=dict(driver='GTiff',**grid,count=1,tiled=True,blockxsize=512,blockysize=512,compress='deflate')
        require_space(stage,width*height*(first.count*np.dtype(first.dtypes[0]).itemsize+3))
        stack.enter_context(rio.Env(GDAL_TIFF_INTERNAL_MASK=True))
        dst=stack.enter_context(rio.open(stage/(band+'.tif'),'w',dtype=first.dtypes[0],**dict(opts,count=first.count)))
        dst.scales=first.scales;dst.offsets=first.offsets
        idx=stack.enter_context(rio.open(stage/(band+'_source.tif'),'w',dtype='uint16',nodata=0,**opts))
        valid=total=0
        for _,win in dst.block_windows(1):
            check()
            dims=int(win.height),int(win.width)
            inside=geometry_mask([poly],dims,dst.window_transform(win),invert=True)
            image=np.zeros((first.count,)+dims,dtype=first.dtypes[0]);src=np.zeros(dims,'uint16')
            for i,v in enumerate(vrts,1):
                mask=(src==0) & (v.read(first.count+1,window=win)>0)
                if not full:mask &= inside
                if masks[i-1] is not None:mask &= masks[i-1].read(1,window=win)>0
                if mask.any():image[:,mask]=v.read(list(first.indexes),window=win)[:,mask];src[mask]=i
            valid+=int(((src>0)&inside).sum());total+=int(inside.sum())
            dst.write(image,window=win);dst.write_mask(src>0,window=win);idx.write(src,1,window=win)
        return round(100*valid/max(1,total),3)

def run(q,rows,folder,token,state,cache=None):
    area=region(q['area']);k=q['sensor']
    folder.mkdir(parents=True,exist_ok=True)
    write(folder/'AOI.geojson',q['area'])
    report=dict(query=q,sources=[],errors=[],warnings=[],coverage={},checks={})
    def save():write(folder/'report.json',report)
    import edition
    def check():edition.gate(state)
    jobs=[];sets=[]
    for i,row in enumerate(rows,1):
        p=folder/('Scene_%02d'%i);m=p/'Metadata';m.mkdir(parents=True,exist_ok=True)
        write(m/'catalog.json',row['raw'])
        report['sources'].append({key:v for key,v in row.items() if key not in ('raw','foot')})
        bands,meta=files(row['raw'],k)
        def clean(name):return re.sub('[^a-zA-Z0-9_.-]','_',name)[:145]
        for name,url in meta.items():
            jobs.append((url,m/(clean(name)+'__'+clean(__import__('cdse').filename(url) or url.split('/')[-1])),None))
        selected={}
        if q['mode']!='meta' and not row['need']:report['errors'].append(f'Scene_{i:02d}: no supported requested bands')
        for name in row['need']:
            if name not in bands:
                report['errors'].append(f'Scene_{i:02d}/{name}: missing from catalog')
                continue
            file=p/multi.filename(q,row,clean(name),bands[name])
            if file in selected.values():file=p/(clean(name)+'_'+file.name)
            jobs.append((bands[name],file,name));selected[name]=file
        sets.append(selected)
    save()
    common=set() if k=='mx' else set.intersection(*(set(s) for s in sets)) if q['merge'] else set()
    if q['merge'] and any(s for s in sets) and not common:report['errors'].append('No common bands')
    elif q['merge'] and common!=set.union(*(set(v) for v in sets)):
        report['errors'].append('Different band sets: originals kept to prevent data loss')
    if q['merge'] and len(rows)>1 and k=='s1':
        groups={(r['raw']['properties'].get('sat:orbit_state'),r['raw']['properties'].get('sat:relative_orbit')) for r in rows}
        if len(groups)>1 or any(None in g for g in groups):
            common=set()
            report['errors'].append('Incompatible or unknown radar orbits')
    if q['merge'] and len(rows)>1 and k=='l' and len({r['raw']['properties'].get('platform',r['id'][:4]) for r in rows})>1:
        common=set()
        report['errors'].append('Different Landsat platforms')
    state.update(total=len(jobs)+len(common),done=0)
    def tick(size,total):
        check();state.update(mb=round(size/1048576,1),size=round(total/1048576,1))
    for url,file,band in jobs:
        check();state.update(file=file.name,mb=0,size=0)
        key=file.relative_to(folder).as_posix()
        try:
            if cache and url in cache:
                require_space(file.parent,Path(cache[url]).stat().st_size);shutil.copyfile(cache[url],file)
            else:fetch(url,file,token,tick)
            if band:
                with rio.open(file) as ds:
                    stats=dict(crs=str(ds.crs),resolution=ds.res,dimensions=ds.shape,scale=ds.scales,offset=ds.offsets,nodata=str(ds.nodata),tags=ds.tags(),band_tags=ds.tags(1))
                    if q.get('quality_level')!='disabled' and band in ('scl','qa_pixel','qa_radsat'):
                        poly=transform_geom('EPSG:4326',ds.crs,mapping(area))
                        counts=np.zeros(4,dtype='int64')
                        for _,window in ds.block_windows(1):
                            check()
                            inside=geometry_mask([poly],(int(window.height),int(window.width)),ds.window_transform(window),invert=True)
                            if not inside.any():continue
                            d=ds.read(1,window=window)[inside]
                            if band=='scl':v=d[d!=0];bad=np.isin(v,[8,9,10]);shadow=v==3;defect=v==1
                            elif band=='qa_pixel':v=d[(d&1)==0];bad=(v&14)>0;shadow=(v&16)>0;defect=np.zeros_like(v)
                            else:v=d;bad=shadow=np.zeros_like(v);defect=v!=0
                            counts+=[len(v),bad.sum(),shadow.sum(),defect.sum()]
                        stats['QA_counts_total_cloud_shadow_defectOrFlags']=counts.tolist()
                        if counts[0] and band!='qa_radsat':
                            stats['cloud_percent_in_scene_AOI']=round(100*counts[1]/counts[0],3)
                            stats['shadow_percent_in_scene_AOI']=round(100*counts[2]/counts[0],3)
                    if q.get('comprehensive_raster'):stats['comprehensive_validation']=raster_validate(file,check)
                    report['checks'][key]=stats
        except InterruptedError:raise
        except Exception as exc:
            report['errors'].append(key+' : '+type(exc).__name__+' '+str(getattr(getattr(exc,'response',None),'status_code','')))
            if band:file.unlink(missing_ok=True)
        state.update(done=state['done']+1,errors=len(report['errors']));save()
    tests=[]
    for i,paths in enumerate(sets,1):
        if not paths or q.get('quality_level')=='disabled':continue
        state.update(file='Band QA / '+str(i),mb=0,size=0)
        try:tests.extend(multi.assess(paths,area,q,i,check))
        except InterruptedError:raise
        except Exception as ex:report['errors'].append('QA '+str(i)+' '+type(ex).__name__)
    if tests:
        report['band_checks']=tests
        state['bandSummary']={k:sum(t['decision']==k for t in tests) for k in ['screened','unverified','review']}
        multi.export(folder,tests);save()
    state['quality']=[dict(file=k,cloud=v['cloud_percent_in_scene_AOI'],shadow=v['shadow_percent_in_scene_AOI']) for k,v in report['checks'].items() if 'cloud_percent_in_scene_AOI' in v]
    merged_paths={}
    for name in sorted(common):
        check();state.update(file='Mosaic / '+name,mb=0,size=0)
        out=folder/'Mosaic';out.mkdir(exist_ok=True);label=name
        try:
            if k=='s2' and q.get('provider')=='cdse' and len({re.search(r'_N(\d{4})_',r['id'])[1] if re.search(r'_N(\d{4})_',r['id']) else None for r in rows})>1:raise ValueError('different processing baselines')
            if k=='s2' and q.get('provider') not in ('pc','hls','cdse') and all(name in r['raw'].get('assets',{}) for r in rows):
                scales=[r['raw']['assets'][name].get('raster:bands') for r in rows]
                if any(s!=scales[0] for s in scales):raise ValueError('scale')
            label=(multi.prefix(k,name,rows[0]['id']) if q.get('prefix') else '')+name
            report['coverage'][name]=mosaic([s[name] for s in sets],area,out,label,check,full=True)
            with rio.open(out/(label+'.tif')) as verify:
                if not verify.crs or not verify.count or not verify.width or not verify.height:raise ValueError('invalid merged raster')
                verify.read(1,window=rio.windows.Window(0,0,1,1))
            merged_paths[name]=out/(label+'.tif')
        except Exception as ex:
            pass  # staged mosaic owns cleanup; never remove an earlier valid output
            if isinstance(ex,InterruptedError):raise
            report['errors'].append('Mosaic/'+name+' : '+type(ex).__name__)
        state.update(done=state['done']+1,errors=len(report['errors']));save()
    if q.get('envi'):
        for i,paths in enumerate([merged_paths] if q['merge'] else sets,1):
            state['file']='ENVI / '+str(i)
            try:edition.envi(folder/'ENVI'/f'Scene_{i:02}',paths,rows[i-1],q,state)
            except InterruptedError:raise
            except Exception as ex:report['errors'].append('ENVI '+type(ex).__name__)
        save()
    if cache or 'combined' in state:
        report['screen']=state.get('screen')
        report['common_valid_pct']=state.get('combined')
        if state.get('combined',0)<100 or state.get('recovery',{}).get('missing_pixels',0)>0:report['warnings'].append('Partial common coverage')
        if any(x<100 for x in report['coverage'].values()):report['warnings'].append('Output contains gaps')
        save()
    if any(x<100 for x in report['coverage'].values()) and 'Output contains gaps' not in report['warnings']:report['warnings'].append('Output contains gaps')
    if state.get('recovery'):
        report['recovery']=state['recovery']
        if state['recovery'].get('reason')=='grid_limit':report['warnings'].append('Automatic pixel coverage check unavailable for this AOI size')
        if state['recovery'].get('reason')=='mixed_platforms':report['warnings'].append('Automatic coverage recovery skipped: mixed Landsat platforms')
    state['warnings']=report['warnings']
    save()
    state['errors']=len(report['errors'])
    state['downloaded_files']=sum(1 for _,p,_ in jobs if p.is_file())
    if q['merge'] and not report['errors'] and merged_paths and set(merged_paths)==set.union(*(set(v) for v in sets)) and all(p.is_file() for p in merged_paths.values()):
        # Keep source metadata and QA reports; remove only scene raster copies created by this job.
        for paths in sets:
            for p in paths.values():
                p.unlink(missing_ok=True);p.with_suffix(p.suffix+'.msk').unlink(missing_ok=True);p.with_suffix(p.suffix+'.aux.xml').unlink(missing_ok=True)
        report['merged_only']=True;save()
    state['expected_files']=len(jobs)
    state['merged_only']=bool(report.get('merged_only'))
    state['output_bands']=len(merged_paths) if q['merge'] else sum(p.is_file() for paths in sets for p in paths.values())
    state['issues']=report['errors'][:12]
    state['coverage']=report['coverage']

def maxar(a,start,end):
    from concurrent.futures import ThreadPoolExecutor
    from urllib.parse import urljoin
    from shapely.geometry import box
    index=json.loads((Path(__file__).parent/'ui/events.json').read_text())
    def match(bounds):return any(a.intersects(box(*b)) for b in bounds)
    acqs=[u for _,bounds,urls in index if match(bounds) for u in urls]
    def items(url):
        d=getjson(url)
        links=[urljoin(url,l['href']) for l in d['links'] if l['rel']=='item']
        bounds=d['extent']['spatial']['bbox']
        return [v for i,v in enumerate(links) if (len(bounds)!=len(links) or match([bounds[i]])) and (not re.fullmatch(r'\d{4}-\d\d-\d\d',v.split('/')[-2]) or start<=v.split('/')[-2]<=end)]
    def item(url):
        if not url.startswith('https://maxar-opendata.s3.amazonaws.com/'):raise ValueError('source')
        f=getjson(url);p=f['properties']
        if not start<=p['datetime'][:10]<=end or not a.intersects(shape(f['geometry'])):return None
        f['original_id']=f['id'];f['id']=p['catalog_id']+'_'+str(p['quadkey'])
        p['eo:cloud_cover']=p.get('tile:clouds_percent')
        for asset in f['assets'].values():asset['href']=urljoin(url,asset['href'])
        f['source_url']=url
        return f
    with ThreadPoolExecutor(8) as pool:
        urls=[v for group in pool.map(items,acqs) for v in group]
        return list(filter(bool,pool.map(item,urls[:100])))
