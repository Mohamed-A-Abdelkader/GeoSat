"""Free Copernicus Data Space OData catalogue and per-band download (no paid S3).
Supports single-granule Sentinel-2 SAFE products. Credentials only in memory.
"""
import re,time,threading
from urllib.parse import urlparse,quote
from concurrent.futures import ThreadPoolExecutor
import requests
from shapely.geometry import box
CAT='https://catalogue.dataspace.copernicus.eu/odata/v1/Products'
DOWNLOAD='https://download.dataspace.copernicus.eu/odata/v1/Products'
IDENTITY='https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token'
credentials=None
_token=None
_exp=0
_lock=threading.RLock()
NAMES={'01':'coastal','02':'blue','03':'green','04':'red','05':'rededge1','06':'rededge2','07':'rededge3','08':'nir','8A':'nir08','09':'nir09','10':'cirrus','11':'swir16','12':'swir22'}

def invalidate():
    global _token,_exp
    with _lock:_token=None;_exp=0

def set_credentials(u,p):
    global credentials,_token,_exp
    with _lock:credentials=(u.strip(),p) if u.strip() and p else None;_token=None;_exp=0

def headers():
    global _token,_exp
    with _lock:
        if not credentials:raise ValueError('Copernicus account required')
        if not _token or time.monotonic()>=_exp:
            r=requests.post(IDENTITY,data={'grant_type':'password','username':credentials[0],'password':credentials[1],'client_id':'cdse-public'},timeout=25)
            r.raise_for_status();j=r.json();_token=j['access_token'];_exp=time.monotonic()+max(1,int(j.get('expires_in',120))-30)
        return {'Authorization':'Bearer '+_token}

def json_get(url,params=None):
    r=requests.get(url,params=params,timeout=25);r.raise_for_status();return r.json()

def nodepath(root,name):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+',name):raise ValueError('Invalid SAFE node')
    return root+'/Nodes('+name+')'

def listnodes(root):
    return json_get(root+'/Nodes')['result']

def filename(url):
    m=re.search(r'/Nodes\(([^/()]+)\)/\$value$',url)
    return m[1] if m else ''

def resolve(f,product):
    root=DOWNLOAD+'('+f['Id']+')';root=nodepath(root,f['Name']);assets={}
    def add(name,node,path,meta=False):
        assets[name]={'href':nodepath(path,node['Name'])+'/$value','filename':node['Name'],'file:size':node.get('ContentLength'), 'roles':['metadata'] if meta else ['data']}
    root_nodes=listnodes(root)
    for n in root_nodes:
        if n['Name'].startswith('MTD_') and n['Name'].endswith('.xml') or n['Name']=='manifest.safe':add(n['Name'],n,root,True)
    gran=nodepath(root,'GRANULE');tiles=listnodes(gran)
    # A multi-granule SAFE must not be silently reduced to one tile.
    if len(tiles)!=1:raise ValueError('multi-granule SAFE')
    tile=nodepath(gran,tiles[0]['Name']);img=nodepath(tile,'IMG_DATA')
    for n in listnodes(tile):
        if n['Name'].startswith('MTD_') and n['Name'].endswith('.xml'):add(n['Name'],n,tile,True)
    if product=='l1c':directories=[(img,None)]
    else:directories=[(nodepath(img,n['Name']),n['Name']) for n in listnodes(img) if n['Name'] in ('R10m','R20m','R60m')]
    preferred={'01':'R60m','02':'R10m','03':'R10m','04':'R10m','05':'R20m','06':'R20m','07':'R20m','08':'R10m','8A':'R20m','09':'R60m','11':'R20m','12':'R20m'}
    for path,res in directories:
        for n in listnodes(path):
            m=re.search(r'_B(0[1-9]|1[0-2]|8A)(?:_\d+m)?\.jp2$',n['Name'])
            if m and (res is None or preferred.get(m[1])==res):add(NAMES[m[1]],n,path)
            elif res=='R20m' and re.search(r'_SCL_20m\.jp2$',n['Name']):add('scl',n,path)
    return assets

def search(q,bb,t,limit):
    w,s,e,n=map(float,bb.split(','));wkt=box(w,s,e,n).wkt;product=q['product'];kind='S2MSI1C' if product=='l1c' else 'S2MSI2A'
    filters=f"Collection/Name eq 'SENTINEL-2' and Online eq true and Attributes/OData.CSC.StringAttribute/any(a:a/Name eq 'productType' and a/OData.CSC.StringAttribute/Value eq '{kind}') and OData.CSC.Intersects(area=geography'SRID=4326;{wkt}') and ContentDate/Start ge {t[0]} and ContentDate/Start le {t[1]} and Attributes/OData.CSC.DoubleAttribute/any(a:a/Name eq 'cloudCover' and a/OData.CSC.DoubleAttribute/Value le {q['cloud']}.0)"
    url=CAT;params={'$filter':filters,'$top':min(100,limit),'$orderby':'ContentDate/Start desc','$expand':'Attributes'};records=[]
    continuations=set();seen=set()
    for _ in range(min(50000,limit*2+1)):
        if url in continuations:break
        continuations.add(url)
        j=json_get(url,params)
        for f in j['value']:
            if f.get("Id") not in seen:records.append(f);seen.add(f.get("Id"))
        url=j.get('@odata.nextLink');params=None
        if not url or len(records)>=limit:break
        if urlparse(url).hostname!='catalogue.dataspace.copernicus.eu':raise ValueError('CDSE pagination')
    def one(f):
        if not re.fullmatch(r'[0-9a-fA-F-]{36}',f['Id']) or not f.get('GeoFootprint'):return None
        cloud=next((a['Value'] for a in f.get('Attributes',[]) if a['Name']=='cloudCover'),None)
        props={'datetime':f['ContentDate']['Start'],'eo:cloud_cover':cloud,'platform':f['Name'][:3]}
        try:assets=resolve(f,product)
        except (requests.RequestException,ValueError,KeyError):assets={};props['geosat:node_error']=True
        return dict(id=f['Name'],geometry=f['GeoFootprint'],properties=props,assets=assets,cdse=f)
    with ThreadPoolExecutor(4) as pool:return [x for x in pool.map(one,records[:limit]) if x is not None]
