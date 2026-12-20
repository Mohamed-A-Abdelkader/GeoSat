"""Catalog sizes and bounded HTTP header checks. Never writes imagery to disk."""
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
import requests, core


def assets(rows,q):
    result={}
    for row in rows:
        raw=row['raw']; bands,meta=core.files(raw,q['sensor'])
        sizes={v.get('href'):v.get('file:size') for v in raw.get('assets',{}).values()}
        for name,url in list(meta.items())+[(n,bands[n]) for n in row['need'] if n in bands]:
            s=sizes.get(url)
            if isinstance(s,bool) or not isinstance(s,(int,float)) or s<=0:s=None
            result.setdefault(url,dict(name=name,size=int(s) if s else None))
    return result


def access(url,token,range_check=False):
    host=urlparse(url).hostname or ''; h={'Accept-Encoding':'identity'}
    if not url.startswith('https://'):raise ValueError('unsupported URL')
    client=requests
    if host=='download.dataspace.copernicus.eu':
        import cdse
        if not cdse.credentials:return dict(status='auth required',size=None)
        h.update(cdse.headers())
    elif host=='landsatlook.usgs.gov':
        import usgs
        if not usgs.credentials:return dict(status='auth required',size=None)
        client=usgs.session(url)
    elif host.endswith('.blob.core.windows.net'):
        signed=core.getjson(core.PC+'/sas/v1/sign',href=url)['href']
        if signed.split('?')[0]!=url:raise ValueError('sign')
        url=signed
    elif host==core.NASA:
        if not token: return dict(status='auth required',size=None)
        h['Authorization']='Bearer '+token
    elif host not in core.OPEN_HOSTS:
        return dict(status='unsupported host',size=None)
    try:
        with client.head(url,headers=h,timeout=(5,8),allow_redirects=True) as r:
            code=r.status_code; ct=r.headers.get('Content-Type','').lower(); size=r.headers.get('Content-Length','')
            if 200<=code<300 and 'text/html' not in ct and not range_check:
                return dict(status='ok (HEAD)',size=int(size) if size.isdigit() and int(size)>0 else None)
            if code in (401,404,410,429) or (code==200 and 'text/html' in ct):
                return dict(status='HTTP '+str(code) if code!=200 else 'HTML/login',size=None)
        with client.get(url,headers=dict(h,Range='bytes=0-0'),stream=True,timeout=(5,8),allow_redirects=True) as r:
            if 'text/html' in r.headers.get('Content-Type','').lower():return dict(status='HTML/login',size=None)
            if r.status_code==206:
                total=r.headers.get('Content-Range','').rsplit('/',1)[-1]
                return dict(status='ok (Range)',size=int(total) if total.isdigit() else None)
            if r.status_code==200:
                # Server ignored Range; do not consume the response body.
                s=r.headers.get('Content-Length','')
                return dict(status='ok (no Range)',size=int(s) if s.isdigit() and int(s)>0 else None)
            return dict(status='HTTP '+str(r.status_code),size=None)
    except requests.RequestException as e:return dict(status=type(e).__name__,size=None)


def inspect(rows,q,token='',level='catalog',limit=24):
    entries=assets(rows,q); limit=max(1,min(100,int(limit))); urls=list(entries)[:limit] if level in ('headers','range') else []
    def one(u):
        try:return u,access(u,token,level=='range')
        except Exception as e:return u,dict(status=type(e).__name__,size=None)
    with ThreadPoolExecutor(max_workers=6) as pool:
        for u,r in pool.map(one,urls):
            entries[u]['status']=r['status']
            if r['size'] is not None:entries[u]['size']=r['size']
    values=list(entries.values())
    missing=[dict(id=r['id'],bands=r['missing']) for r in rows if r['missing']]
    return dict(files=len(values),known=sum(v['size'] is not None for v in values),bytes=sum(v['size'] or 0 for v in values),checked=len(urls),reachable=sum(v.get('status','').startswith('ok') for v in values),issues=[dict(name=v['name'],status=v['status']) for v in values if 'status' in v and not v['status'].startswith('ok')],missing=missing)
