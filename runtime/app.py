import os as _os, sys as _sys, pathlib as _path, traceback as _tb, faulthandler as _fh
_logdir=_path.Path(_os.environ.get('LOCALAPPDATA',str(_path.Path.home())))/'GeoSat'
_logdir.mkdir(parents=True,exist_ok=True)
_startlog=(_logdir/'startup-diagnostic.log').open('w',encoding='utf-8',buffering=1)
_sys.stderr=_startlog
if '--dev' not in _sys.argv: _sys.stdout=_startlog
_fh.enable(file=_startlog)
print('GeoSat Desktop 1.0.14 startup; Python '+_sys.version,file=_startlog,flush=True)
_sys.excepthook=lambda typ,val,tb: _tb.print_exception(typ,val,tb,file=_startlog)
import ctypes as c,os,sys,time,json,threading,webbrowser,subprocess,secrets,traceback,urllib.request,zipfile,shutil,sqlite3,platform,re,hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from datetime import datetime
import requests
import core,quality,edition,preflight,usgs,cdse,jobs,hyperspectral,hyper_review,hyperion
from safety113 import atomic_bytes, require_space, raster_validate
from shapely.geometry import shape, mapping, box
from shapely import wkb as shapely_wkb
from shapely.ops import unary_union

home=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'GeoSat'
home.mkdir(parents=True,exist_ok=True)
offline_dir=home/'offline_maps'
offline_dir.mkdir(parents=True,exist_ok=True)
offline_state={'status':'not_downloaded','progress':0,'message':'','path':''}
offline_lock=threading.Lock()
def geofabrik_download():
    global offline_state
    url='https://download.geofabrik.de/africa/egypt-latest-free.gpkg.zip'
    part=offline_dir/'egypt-latest-free.gpkg.zip.part'
    final=offline_dir/'egypt-latest-free.gpkg.zip'
    try:
        with offline_lock: offline_state.update(status='downloading',progress=0,message='جاري تنزيل بيانات OpenStreetMap لمصر',path='')
        req=urllib.request.Request(url,headers={'User-Agent':'GeoSat/0.7.2 (offline map data)'})
        with urllib.request.urlopen(req,timeout=60) as response, open(part,'wb') as out:
            total=int(response.headers.get('Content-Length') or 0); done=0
            require_space(offline_dir,total)
            while True:
                chunk=response.read(1024*1024)
                if not chunk: break
                require_space(offline_dir,len(chunk));out.write(chunk); done+=len(chunk)
                with offline_lock: offline_state['progress']=round(done*100/total,1) if total else 0
        with zipfile.ZipFile(part) as z:
            bad=z.testzip()
            if bad: raise RuntimeError('ملف مضغوط غير سليم: '+bad)
            gpkg=[n for n in z.namelist() if n.lower().endswith('.gpkg') and not n.startswith('/') and '..' not in Path(n).parts]
            if not gpkg: raise RuntimeError('لم يتم العثور على ملف GeoPackage داخل الحزمة')
            info=z.getinfo(gpkg[0])
            if info.file_size>4*1024*1024*1024: raise RuntimeError('حجم الملف المستخرج أكبر من الحد المسموح')
            gpkg_name=Path(gpkg[0]).name
            gpkg_target=offline_dir/gpkg_name
            temp_target=offline_dir/(gpkg_name+'.part')
            with z.open(gpkg[0]) as src_file, open(temp_target,'wb') as dst_file:
                shutil.copyfileobj(src_file,dst_file,1024*1024)
            temp_target.replace(gpkg_target)
        part.replace(final)
        gpkg_path=str(gpkg_target)
        with offline_lock: offline_state.update(status='ready',progress=100,message='تم تنزيل بيانات مصر وتجهيزها للاستخدام دون اتصال',path=gpkg_path)
    except Exception as exc:
        with offline_lock: offline_state.update(status='error',message=str(exc)[:240],path='')
        try: part.unlink(missing_ok=True)
        except Exception: pass


def local_gpkg_features(bounds, limit=5000):
    """Read visible OSM features from the optional local Geofabrik GeoPackage."""
    gpkg=Path(offline_state.get('path') or '')
    if not gpkg.is_file():
        candidates=list(offline_dir.glob('*.gpkg'))
        if not candidates: return {'error':'offline_not_ready','features':[]}
        gpkg=candidates[0]
        offline_state.update(status='ready',path=str(gpkg),progress=100)
    west,south,east,north=[float(v) for v in bounds]
    if not (-180<=west<east<=180 and -90<=south<north<=90):
        return {'error':'invalid_bounds','features':[]}
    conn=sqlite3.connect(f'file:{gpkg.as_posix()}?mode=ro',uri=True,timeout=8)
    conn.row_factory=sqlite3.Row
    features=[]
    try:
        contents={r['table_name']:r['srs_id'] for r in conn.execute("SELECT table_name,srs_id FROM gpkg_contents")}
        for table in ('lines','points','multilinestrings','multipolygons'):
            if table not in contents: continue
            cols=[r['name'] for r in conn.execute(f'PRAGMA table_info("{table}")')]
            if 'geom' not in cols: continue
            # Geofabrik extracts use EPSG:4326. Refuse unknown projected CRS rather than draw misplaced features.
            srs=int(contents[table])
            if srs not in (4326,): continue
            rtree=f'rtree_{table}_geom'
            has_rtree=conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(rtree,)).fetchone()
            if has_rtree:
                ids=[r[0] for r in conn.execute(f'SELECT id FROM "{rtree}" WHERE minx<=? AND maxx>=? AND miny<=? AND maxy>=? LIMIT ?',(east,west,north,south,limit))]
                if not ids: continue
                # Query in bounded batches to avoid huge SQL parameter lists.
                for off in range(0,len(ids),400):
                    batch=ids[off:off+400]
                    marks=','.join('?' for _ in batch)
                    for row in conn.execute(f'SELECT * FROM "{table}" WHERE fid IN ({marks})',batch):
                        props={k:row[k] for k in cols if k not in ('geom','fid') and row[k] is not None}
                        blob=row['geom']
                        if not blob or len(blob)<8: continue
                        flags=blob[3]; env=(flags>>1)&7; envbytes={0:0,1:32,2:48,3:48,4:64}.get(env,0)
                        try: geom=shapely_wkb.loads(blob[8+envbytes:])
                        except Exception: continue
                        if geom.is_empty or not geom.intersects(box(west,south,east,north)): continue
                        kind='road' if table in ('lines','multilinestrings') and props.get('highway') else 'place' if props.get('place') or props.get('boundary')=='administrative' else ''
                        if not kind: continue
                        features.append({'type':'Feature','geometry':mapping(geom),'properties':props|{'_kind':kind}})
                        if len(features)>=limit: return {'features':features,'count':len(features),'source':'local'}
            else:
                # No spatial index: avoid a full-country table scan.
                continue
    finally: conn.close()
    return {'features':features,'count':len(features),'source':'local'}

prefs=home/'settings.json'
try:
    cfg=json.loads(prefs.read_text(encoding='utf-8-sig')) if prefs.is_file() else {}
    if not isinstance(cfg,dict): raise ValueError('Invalid settings object')
except (ValueError,OSError):
    traceback.print_exc()
    cfg={}
root=Path(cfg.get('folder',Path.home()/'Downloads'/'GeoSat'))
secret=home/'earthdata.bin'
account_secret=home/'provider_accounts.bin'
state={'busy':False}
queue=jobs.Queue(home/'Jobs')
launch_lock=threading.Lock()
rows=[];query={};emit_rows=[];hyperion_rows=[];last_hyperion_search_diagnostics={};emit_cache=home/'emit_search_cache.json';hyperion_cache=home/'hyperion_search_cache_v113.json';hyperion_diag_cache=home/'hyperion_search_diagnostics_v113.json';last=time.time()
try:
    _cached=json.loads(emit_cache.read_text(encoding='utf-8')) if emit_cache.is_file() else []
    emit_rows=_cached if isinstance(_cached,list) else []
except Exception:
    emit_rows=[]
try:
    _hyperion_cached=json.loads(hyperion_cache.read_text(encoding='utf-8')) if hyperion_cache.is_file() else []
    hyperion_rows=_hyperion_cached if isinstance(_hyperion_cached,list) else []
except Exception:
    hyperion_rows=[]
try:
    _hyperion_diag_cached=json.loads(hyperion_diag_cache.read_text(encoding='utf-8')) if hyperion_diag_cache.is_file() else {}
    last_hyperion_search_diagnostics=_hyperion_diag_cached if isinstance(_hyperion_diag_cached,dict) else {}
except Exception:
    last_hyperion_search_diagnostics={}
emit_download_state={'status':'idle','progress':0,'completed_files':0,'total_files':0,'message':'','files':[],'errors':[],'active_files':{},'file_totals':{},'downloaded_bytes':0,'download_total_bytes':0,'speed_bps':0,'eta_seconds':None}
emit_download_lock=threading.Lock();emit_download_stop=False
hyperion_download_state={'status':'idle','progress':0,'completed_files':0,'total_files':0,'message':'','files':[],'errors':[],'downloaded_bytes':0,'download_total_bytes':0,'speed_bps':0,'eta_seconds':None}
hyperion_download_lock=threading.Lock();hyperion_download_stop=False
hyperion_search_lock=threading.Lock()
hyperion_search_state={'status':'idle','searchId':None,'stage':'idle','message':'','progress':{},'rows':[],'error':None,'fingerprint':None,'startedAt':None,'finishedAt':None}
hyperion_search_cancel=threading.Event()
hyperion_search_thread=None
key=secrets.token_hex(24)
ui=Path(__file__).parent/'ui'

def vault(b,save):
    class Blob(c.Structure):
        _fields_=[('n',c.c_uint32),('p',c.c_void_p)]
    buf=c.create_string_buffer(b)
    src=Blob(len(b),c.addressof(buf));out=Blob()
    fn=c.windll.crypt32.CryptProtectData if save else c.windll.crypt32.CryptUnprotectData
    if not fn(c.byref(src),None,None,None,None,1,c.byref(out)):raise ValueError('NASA')
    try:return c.string_at(out.p,out.n)
    finally:c.windll.kernel32.LocalFree(c.c_void_p(out.p))



def _load_provider_accounts():
    if not account_secret.is_file(): return {}
    try:
        return json.loads(vault(account_secret.read_bytes(),False).decode('utf-8'))
    except Exception:
        return {}

def _save_provider_accounts(accounts):
    if os.name!='nt': raise ValueError('Accounts require Windows DPAPI')
    atomic_bytes(account_secret,vault(json.dumps(accounts).encode('utf-8'),True))


def _restore_saved_provider_credentials():
    """Restore encrypted provider credentials for the current Windows user."""
    try:
        accounts = _load_provider_accounts()
        # Migrate the older duplicate EMIT token into the single Earthdata vault.
        emit = accounts.get('emit', {}) if isinstance(accounts, dict) else {}
        if isinstance(emit, dict) and emit.get('token') and not secret.is_file() and os.name == 'nt':
            atomic_bytes(secret,vault(str(emit['token']).strip().encode('utf-8'), True))
        if isinstance(emit, dict) and 'token' in emit:
            emit.pop('token', None)
            accounts['emit'] = emit
            _save_provider_accounts(accounts)
        landsat = accounts.get('usgs', {}) if isinstance(accounts, dict) else {}
        if landsat.get('username') and landsat.get('password'):
            usgs.set_credentials(landsat['username'], landsat['password'])
        copernicus = accounts.get('cdse', {}) if isinstance(accounts, dict) else {}
        if copernicus.get('username') and copernicus.get('password'):
            cdse.set_credentials(copernicus['username'], copernicus['password'])
    except Exception:
        # Credential restore is best-effort; Settings reports whether a vault
        # entry exists and the user can re-enter credentials if DPAPI rejects it.
        pass


_restore_saved_provider_credentials()


def _get_nasa_token(auto_renew=True):
    if not secret.is_file(): return ''
    token=vault(secret.read_bytes(),False).decode()
    if auto_renew:
        try:
            import base64
            parts=token.split('.')
            if len(parts)>=2:
                payload=parts[1]+'='*((4-len(parts[1])%4)%4)
                claims=json.loads(base64.urlsafe_b64decode(payload.encode()))
                exp=float(claims.get('exp',0))
                if exp and exp-time.time()<7*86400:
                    token=_nasa_renew_token(token) and vault(secret.read_bytes(),False).decode()
        except ValueError:
            raise
        except Exception:
            pass
    return token

def _nasa_renew_token(token):
    import requests
    # Accept a pasted raw token or a copied Bearer-prefixed value; never log or return the token.
    token=str(token or '').strip().strip('"').strip("'")
    if token.lower().startswith('bearer '): token=token[7:].strip()
    if not token: raise ValueError('NASA: empty token')
    try:
        r=requests.post('https://urs.earthdata.nasa.gov/api/users/renew_token',
                        headers={'Authorization':'Bearer '+token,'Accept':'application/json'},
                        timeout=(15,45))
    except requests.RequestException as e:
        raise ValueError('NASA network error: '+type(e).__name__)
    try: data=r.json()
    except Exception: data={}
    if r.status_code in (401,403):
        # Return only the provider's non-secret error code/description for troubleshooting.
        code=str(data.get('error','authentication_rejected'))[:80]
        desc=str(data.get('error_description','NASA rejected the supplied token'))[:220]
        raise ValueError(f'NASA HTTP {r.status_code}: {code} — {desc}')
    if not r.ok:
        raise ValueError(f'NASA HTTP {r.status_code}: {str(data.get("error_description") or r.reason)[:220]}')
    new_token=data.get('access_token')
    if not new_token: raise ValueError('NASA response did not contain an access_token')
    if os.name!='nt': raise ValueError('Accounts require Windows DPAPI')
    atomic_bytes(secret,vault(new_token.encode(),True))
    accounts=_load_provider_accounts()
    emit=accounts.get('emit',{}) if isinstance(accounts.get('emit',{}),dict) else {}
    emit.pop('token',None)
    emit.pop('lastTestError',None)
    emit.update(verified=True,expiration=data.get('expiration_date'),lastTestAt=datetime.now().isoformat())
    accounts['emit']=emit
    _save_provider_accounts(accounts)
    return {'connected':True,'expiration':data.get('expiration_date'),'renewed':True}

_usgs_m2m={'api_key':None,'username':None}

def _usgs_m2m_request(endpoint,payload=None,_retry_auth=True,stop_cb=None):
    import requests
    def check_cancel():
        if stop_cb and stop_cb(): raise InterruptedError('Hyperion search stopped by user')
    def wait_retry(seconds):
        deadline=time.monotonic()+max(0,float(seconds))
        while time.monotonic()<deadline:
            check_cancel();time.sleep(min(.2,max(0,deadline-time.monotonic())))
    check_cancel()
    url='https://m2m.cr.usgs.gov/api/api/json/stable/'+endpoint
    headers={'Content-Type':'application/json'}
    if _usgs_m2m.get('api_key') and endpoint!='login-token': headers['X-Auth-Token']=_usgs_m2m['api_key']
    r=None
    max_attempts=1 if endpoint in ('download-options','scene-metadata','scene-list-add','scene-list-remove','download-request') else 4
    for attempt in range(max_attempts):
        check_cancel()
        try:
            timeout=(8,30) if endpoint in ('dataset-search','scene-search','download-options','permissions') else (15,60)
            r=requests.post(url,json=payload or {},headers=headers,timeout=timeout)
            check_cancel()
            if r.status_code in (429,500,502,503,504) and attempt<max_attempts-1:
                delay=r.headers.get('Retry-After')
                try: delay=max(1,min(30,float(delay))) if delay else min(2**attempt,12)
                except (TypeError,ValueError): delay=min(2**attempt,12)
                wait_retry(delay);continue
            if r.status_code >= 400:
                try:
                    body=r.json()
                except ValueError: body={}
                code=str(body.get('errorCode') or '')[:80] if isinstance(body,dict) else ''
                detail=str(body.get('errorMessage') or '')[:350] if isinstance(body,dict) else ''
                raise ValueError(f'USGS {endpoint} HTTP {r.status_code}' + (f' ({code}): {_diagnostic_redact(detail)}' if code else ''))
            r.raise_for_status();break
        except requests.RequestException:
            if attempt>=max_attempts-1: raise
            wait_retry(min(2**attempt,12))
    data=r.json()
    if data.get('errorCode'):
        code=str(data.get('errorCode'));message=str(data.get('errorMessage') or 'USGS M2M request failed')[:260]
        if code in ('LOGIN_ERROR','TOKEN_INVALID','AUTH_ERROR'):
            if _retry_auth and endpoint!='login-token':
                account=_load_provider_accounts().get('hyperion',{})
                if account.get('username') and account.get('token'):
                    _usgs_m2m['api_key']=None
                    fresh=_usgs_m2m_request('login-token',{'username':account['username'],'token':account['token']},False,stop_cb=stop_cb)
                    if fresh:
                        _usgs_m2m['api_key']=fresh
                        _usgs_m2m['username']=account['username']
                        return _usgs_m2m_request(endpoint,payload,False,stop_cb=stop_cb)
            raise ValueError('usgs_m2m_auth')
        raise ValueError(f'USGS M2M {endpoint} failed ({code}): {message}')
    return data.get('data')

def _permission_names(value):
    names=[]
    def walk(v):
        if isinstance(v,dict):
            for k,x in v.items():
                names.append(str(k).casefold())
                walk(x)
        elif isinstance(v,(list,tuple,set)):
            for x in v: walk(x)
        elif isinstance(v,(str,int,float)):
            names.append(str(v).casefold())
    walk(value)
    return set(names)

def _usgs_m2m_login(username,app_token,save=True,stop_cb=None):
    data=_usgs_m2m_request('login-token',{'username':username,'token':app_token},stop_cb=stop_cb)
    if not data: raise ValueError('usgs_m2m_auth')
    _usgs_m2m['api_key']=data
    _usgs_m2m['username']=username
    permissions=_usgs_m2m_request('permissions',stop_cb=stop_cb)
    discovery_error=None
    try: datasets,hyperion_datasets=hyperion.discover_hyperion_datasets(lambda endpoint,payload=None:_usgs_m2m_request(endpoint,payload,stop_cb=stop_cb))
    except Exception as exc: datasets,hyperion_datasets=[],[];discovery_error=str(exc)[:300]
    permission_names=_permission_names(permissions)
    can_download=any('download' in name for name in permission_names)
    if save:
        accounts=_load_provider_accounts()
        accounts['hyperion']={'username':username,'token':app_token,'verified':True,
                              'datasetCount':len(datasets),'hyperionDatasetCount':len(hyperion_datasets),
                              'downloadPermission':can_download,'lastTestAt':datetime.now().isoformat()}
        _save_provider_accounts(accounts)
    return {'connected':True,'permissions':permissions,'hyperionDatasets':hyperion_datasets,
            'datasetCount':len(datasets),'downloadPermission':can_download,'discoveryError':discovery_error,
            'hyperionDatasetAliases':[str(d.get('datasetAlias') or d.get('datasetName') or '') for d in hyperion_datasets]}


def _ensure_usgs_m2m(stop_cb=None):
    if stop_cb and stop_cb(): raise InterruptedError('Hyperion search stopped by user')
    if _usgs_m2m.get('api_key'): return
    account=_load_provider_accounts().get('hyperion',{})
    if account.get('username') and account.get('token'):
        _usgs_m2m_login(account['username'],account['token'],False,stop_cb=stop_cb)
    else:
        raise ValueError('usgs_m2m_auth')


def _hyperion_scene_search(area,start_date,end_date,limit=50,level_preference='auto',stop_cb=None,progress_cb=None,all_intersecting=False):
    auth_started=time.perf_counter()
    if progress_cb: progress_cb({'stage':'authentication','message':'Checking USGS M2M session'})
    _ensure_usgs_m2m(stop_cb=stop_cb)
    auth_elapsed=time.perf_counter()-auth_started
    def request(endpoint,payload=None):
        if stop_cb and stop_cb(): raise InterruptedError('Hyperion search stopped by user')
        return _usgs_m2m_request(endpoint,payload,stop_cb=stop_cb)
    result=hyperion.search_public_scenes(request,area,start_date,end_date,limit,level_preference,
                                  stop_cb=stop_cb,progress_cb=progress_cb,all_intersecting=all_intersecting)
    diagnostics=result.setdefault('diagnostics',{})
    timings=diagnostics.setdefault('timingsSeconds',{})
    timings['authentication']=round(auth_elapsed,3)
    timings['totalIncludingAuthentication']=round(auth_elapsed+float(timings.get('total') or 0),3)
    return result


def _hyperion_search_worker(search_id, params, cancel_event):
    global hyperion_rows,last_hyperion_search_diagnostics
    def is_current():
        with hyperion_search_lock:
            return hyperion_search_state.get('searchId')==search_id
    def progress(patch):
        if not is_current(): return
        with hyperion_search_lock:
            hyperion_search_state['stage']=str(patch.get('stage') or 'searching')
            hyperion_search_state['progress']=dict(patch)
            hyperion_search_state['message']=str(patch.get('message') or patch.get('stage') or 'Searching USGS')
    try:
        result=_hyperion_scene_search(params.get('area',{}),params.get('start'),params.get('end'),
            params.get('limit',50),params.get('levelPreference','auto'),
            stop_cb=cancel_event.is_set,progress_cb=progress,all_intersecting=bool(params.get("allIntersecting")))
        if not is_current(): return
        result_rows=result.get('rows',[]) or []
        with hyperion_search_lock:
            if hyperion_search_state.get('searchId')!=search_id: return
            hyperion_rows=result_rows
            last_hyperion_search_diagnostics=result.get('diagnostics') or {}
            hyperion_search_state.update(status='cancelled' if cancel_event.is_set() else 'complete',
                stage='cancelled' if cancel_event.is_set() else 'complete',
                message='Search stopped; showing results collected so far' if cancel_event.is_set() else 'Search complete',
                rows=result_rows,result=_diagnostic_redact({k:v for k,v in result.items() if k!='rows'}),
                error=None,finishedAt=datetime.now().isoformat())
        try:
            hyperion_diag_cache.write_text(json.dumps(last_hyperion_search_diagnostics,ensure_ascii=False),encoding='utf-8')
            hyperion_cache.write_text(json.dumps(result_rows,ensure_ascii=False),encoding='utf-8')
        except Exception: pass
        if result.get('dataset'):
            try:
                accounts=_load_provider_accounts();account=accounts.get('hyperion',{})
                account.update(verified=True,hyperionDatasetCount=int(result.get('datasetMatches') or account.get('hyperionDatasetCount') or 0),
                    downloadPermission=bool(result.get('downloadPermission')),hyperionDatasetAlias=result.get('dataset'),hyperionDatasetAliases=result.get('datasets') or [result.get('dataset')])
                accounts['hyperion']=account;_save_provider_accounts(accounts)
            except Exception: pass
    except InterruptedError as exc:
        if not is_current(): return
        with hyperion_search_lock:
            hyperion_search_state.update(status='cancelled',stage='cancelled',message='Search stopped by user',
                error=None,finishedAt=datetime.now().isoformat())
    except Exception as exc:
        if not is_current(): return
        with hyperion_search_lock:
            hyperion_search_state.update(status='failed',stage='failed',message='Hyperion search failed',
                error=_diagnostic_redact(str(exc))[:700],finishedAt=datetime.now().isoformat())
            last_hyperion_search_diagnostics=_diagnostic_redact(getattr(exc,'diagnostics',{'error':str(exc),'params':params}))
            try: hyperion_diag_cache.write_text(json.dumps(last_hyperion_search_diagnostics,ensure_ascii=False),encoding='utf-8')
            except OSError: pass



def _hyperion_download_worker(selected,destination,label,processing_options=None):
    global hyperion_download_state,hyperion_download_stop
    started=time.monotonic();last_stamp=started;last_bytes=0
    def stopped(): return bool(hyperion_download_stop)
    def update(patch):
        nonlocal last_stamp,last_bytes
        with hyperion_download_lock:
            hyperion_download_state.update(patch)
            active=hyperion_download_state.setdefault('active_files',{})
            if patch.get('current_file'):
                active[patch['current_file']]={'filename':patch['current_file'],'bytes':int(patch.get('file_bytes') or 0),'total':int(patch.get('file_total_bytes') or 0)}
            if patch.get('last_file'):
                last_file=patch['last_file']
                if not any(f.get('filename')==last_file.get('filename') and f.get('entityId')==last_file.get('entityId') for f in hyperion_download_state.setdefault('files',[])):
                    hyperion_download_state['files'].append(last_file)
                active.pop(last_file.get('filename'),None)
            done=int(hyperion_download_state.get('completed_files') or 0)
            total=int(hyperion_download_state.get('total_files') or 0)
            completed_bytes=sum(int(f.get('size') or 0) for f in hyperion_download_state.get('files',[]))
            active_bytes=sum(int(f.get('bytes') or 0) for f in active.values())
            downloaded=completed_bytes+active_bytes
            hyperion_download_state['downloaded_bytes']=downloaded
            totals=[int(f.get('total') or 0) for f in active.values() if int(f.get('total') or 0)>0]
            planned=int(hyperion_download_state.get('planned_total_bytes') or 0)
            if planned>0:
                hyperion_download_state['download_total_bytes']=planned
            elif totals:
                hyperion_download_state['download_total_bytes']=completed_bytes+sum(totals)
            elif done==total and total:
                hyperion_download_state['download_total_bytes']=completed_bytes
            if total:
                if hyperion_download_state.get('download_total_bytes'):
                    hyperion_download_state['progress']=round(min(99.9,100*downloaded/max(1,hyperion_download_state['download_total_bytes'])),1)
                else:
                    hyperion_download_state['progress']=round(min(99.9,100*done/total),1)
            stamp=time.monotonic();elapsed=max(.001,stamp-last_stamp)
            if elapsed>=.75:
                instant=max(0,(downloaded-last_bytes)/elapsed);old=float(hyperion_download_state.get('speed_bps') or 0)
                hyperion_download_state['speed_bps']=instant if not old else old*.7+instant*.3
                last_stamp=stamp;last_bytes=downloaded
            speed=float(hyperion_download_state.get('speed_bps') or 0)
            total_bytes=int(hyperion_download_state.get('download_total_bytes') or 0)
            hyperion_download_state['eta_seconds']=round(max(0,total_bytes-downloaded)/speed) if speed>0 and total_bytes>=downloaded else None
    try:
        result=hyperion.download_worker(lambda endpoint,payload=None:_usgs_m2m_request(endpoint,payload,stop_cb=stopped),selected,destination,update,stopped,label,processing_options or {})
        with hyperion_download_lock:
            hyperion_download_state.update(result)
            final_status=str(result.get('status') or 'complete')
            final_progress=float(result.get('progress',100 if final_status=='complete' else 0) or 0)
            final_message=str(result.get('message') or (
                'All selected Hyperion calibrated channels downloaded and verified.'
                if final_status=='complete' else 'Hyperion download finished with missing bands.'
            ))
            hyperion_download_state.update(status=final_status,progress=final_progress,message=final_message,
                                           eta_seconds=0,speed_bps=0,active_files={})
    except InterruptedError as exc:
        with hyperion_download_lock: hyperion_download_state.update(status='cancelled',message=str(exc),active_files={})
    except Exception as exc:
        clean=_diagnostic_redact(str(exc)[:500])
        with hyperion_download_lock: hyperion_download_state.update(status='failed',message=clean,errors=[clean],active_files={})

def folder():
    shell=c.windll.shell32
    class Info(c.Structure):
        _fields_=[('owner',c.c_void_p),('root',c.c_void_p),('display',c.c_wchar_p),('title',c.c_wchar_p),('flags',c.c_uint),('callback',c.c_void_p),('param',c.c_void_p),('image',c.c_int)]
    info=Info(title='GeoSat',flags=0x41)
    c.windll.ole32.CoInitialize(None)
    shell.SHBrowseForFolderW.restype=c.c_void_p
    ptr=shell.SHBrowseForFolderW(c.byref(info))
    if ptr:
        buf=c.create_unicode_buffer(1024)
        ok=shell.SHGetPathFromIDListW(c.c_void_p(ptr),buf)
        c.windll.ole32.CoTaskMemFree(c.c_void_p(ptr))
        if ok:return Path(buf.value)

def browse(url,app=False):
    for binary in ('Google/Chrome/Application/chrome.exe','Microsoft/Edge/Application/msedge.exe'):
        for keyname in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA'):
            if not os.environ.get(keyname):continue
            path=Path(os.environ[keyname])/binary
            if path.is_file():
                try:
                    subprocess.Popen([str(path)]+(['--app='+url,'--window-size=1280,860'] if app else [url]))
                    return
                except OSError:
                    traceback.print_exc()
    if not webbrowser.open(url):
        print("Open this URL in your browser: "+url,flush=True)

def _emit_download_worker(selected_granules, token, destination):
    global emit_download_state,emit_download_stop
    now=time.monotonic()
    with emit_download_lock:
        emit_download_state={'status':'downloading','progress':0,'completed_files':0,'total_files':len(selected_granules)*3,
          'message':'Starting parallel EMIT product download','current_file':'','current_scene':'','current_folder':'','files':[],'errors':[],
          'active_files':{},'file_totals':{},'downloaded_bytes':0,'download_total_bytes':0,'speed_bps':0,'eta_seconds':None,
          'parallel_limit':3,'last_speed_stamp':now,'last_speed_bytes':0}
    def stopped(): return bool(emit_download_stop)
    def update(patch):
        with emit_download_lock:
            last_file=patch.get('last_file')
            emit_download_state.update({k:v for k,v in patch.items() if k not in ('last_file','file_bytes','file_total_bytes','current_file','file_type','current_scene')})
            active=emit_download_state.setdefault('active_files',{})
            totals=emit_download_state.setdefault('file_totals',{})
            current_name=patch.get('current_file')
            scene=patch.get('current_scene') or emit_download_state.get('current_scene') or ''
            key=(scene+'|'+current_name) if current_name else None
            if current_name:
                if patch.get('file_total_bytes'):totals[key]=int(patch['file_total_bytes'])
                active[key]={'filename':current_name,'scene':scene,'bytes':int(patch.get('file_bytes') or 0),
                             'total':int(patch.get('file_total_bytes') or totals.get(key,0)),'type':patch.get('file_type','')}
                emit_download_state['current_file']=current_name
            if last_file:
                known={f.get('filename') for f in emit_download_state.get('files',[])}
                if last_file.get('filename') not in known:emit_download_state.setdefault('files',[]).append(last_file)
                completed_key=next((k for k,v in active.items() if v.get('filename')==last_file.get('filename')),None)
                if completed_key:active.pop(completed_key,None)
                if completed_key:totals[completed_key]=int(last_file.get('size') or totals.get(completed_key,0))
            completed_size=sum(int(f.get('size') or 0) for f in emit_download_state.get('files',[]))
            active_size=sum(int(v.get('bytes') or 0) for v in active.values())
            total_size=sum(int(v or 0) for v in totals.values())
            downloaded=completed_size+active_size
            emit_download_state['downloaded_bytes']=downloaded
            emit_download_state['download_total_bytes']=total_size
            if total_size>0:emit_download_state['progress']=round(min(99.9,100*downloaded/total_size),1)
            stamp=time.monotonic();old_stamp=emit_download_state.get('last_speed_stamp',stamp);old_bytes=emit_download_state.get('last_speed_bytes',downloaded)
            elapsed=max(0.001,stamp-old_stamp);previous=float(emit_download_state.get('speed_bps') or 0)
            speed=previous
            if elapsed>=0.75:
                instant=max(0,(downloaded-old_bytes)/elapsed)
                speed=instant if not previous else previous*0.72+instant*0.28
                emit_download_state['last_speed_stamp']=stamp;emit_download_state['last_speed_bytes']=downloaded
            emit_download_state['speed_bps']=round(speed,1)
            emit_download_state['eta_seconds']=round(max(0,total_size-downloaded)/speed) if speed>0 and total_size>=downloaded else None
            if not total_size:
                total=max(1,int(emit_download_state.get('total_files') or 1));done=int(emit_download_state.get('completed_files',0))
                emit_download_state['progress']=round(100*done/total,1)
    def progress(patch):update(patch)
    try:
        result=hyperspectral.download_emit_granules(selected_granules,token,destination,progress,update,stopped)
        with emit_download_lock:
            emit_download_state.update(result)
            emit_download_state.update(status='complete',progress=100,message='All selected EMIT products downloaded and verified',
                active_files={},eta_seconds=0,speed_bps=0)
    except InterruptedError as exc:
        with emit_download_lock:emit_download_state.update(status='cancelled',message=str(exc),active_files={})
    except Exception as exc:
        clean=_diagnostic_redact(str(exc)[:500])
        with emit_download_lock:emit_download_state.update(status='failed',message=clean,errors=[clean],active_files={})



def _diagnostic_redact(value):
    """Remove credentials, signed URLs and authentication material from diagnostics."""
    secret_keys=re.compile(r"(token|password|authorization|cookie|api.?key|secret|signed.?url|download.?url|access.?key|refresh|session.?key)",re.I)
    if isinstance(value,dict):
        return {str(k):("[REDACTED]" if secret_keys.search(str(k)) else _diagnostic_redact(v))
                for k,v in value.items() if not secret_keys.search(str(k))}
    if isinstance(value,(list,tuple)):
        return [_diagnostic_redact(v) for v in value]
    if isinstance(value,str):
        text=value
        text=re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+",r"\1[REDACTED]",text)
        text=re.sub(r"(?i)(token|password|authorization|cookie|api[_-]?key)\s*[:=]\s*[^\s,;]+",r"\1=[REDACTED]",text)
        text=re.sub(r"https?://\S+", "[URL REDACTED]", text)
        text=re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[EMAIL REDACTED]", text)
        actual_username=str(globals().get('_usgs_m2m', {}).get('username') or '')
        if actual_username: text=re.sub(r'(?<![A-Za-z0-9_])'+re.escape(actual_username)+r'(?![A-Za-z0-9_])','[USERNAME REDACTED]',text,flags=re.I)
        user_home=os.path.expanduser("~")
        if user_home and user_home not in ("/","\\"):
            text=text.replace(user_home,"[USER_HOME]").replace(user_home.replace("\\","/"),"[USER_HOME]")
        return text[:1000]
    if value is None or isinstance(value,(int,float,bool)):
        return value
    return str(value)[:500]


def _hyperion_diagnostic_report():
    """Build a small, credential-free text report for support/debugging."""
    from datetime import datetime, timezone
    search_diag=_diagnostic_redact(last_hyperion_search_diagnostics or {})
    with hyperion_search_lock:
        # Avoid embedding an unbounded copy of all band records in the support report.
        search_state=_diagnostic_redact({k:v for k,v in hyperion_search_state.items() if k!='rows'})
        search_state['rowCount']=len(hyperion_search_state.get('rows') or [])
    with hyperion_download_lock:
        state=dict(hyperion_download_state)
    selected_ids=[str(x.get('sceneId')) for x in (state.get('selectedScenes') or []) if x.get('sceneId')]
    selected_rows=[r for r in hyperion_rows if str(r.get('id') or r.get('entityId')) in selected_ids]
    rows_for_report=selected_rows+[r for r in hyperion_rows if r not in selected_rows][:max(0,20-len(selected_rows))]
    rows_summary=[]
    for row in rows_for_report[:20]:
        options=[]
        for option in row.get('options',[]) or []:
            band_items=option.get('bandItems') or []
            options.append({
                'level':option.get('processingLevel') or option.get('id'),
                'productName':option.get('productName'),
                'sourceDatasets':option.get('sourceDatasets'),
                'downloadSystem':option.get('downloadSystem'),
                'availabilityMode':option.get('availabilityMode'),
                'bulkAvailable':option.get('bulkAvailable'),
                'sizeBytes':option.get('sizeBytes'),
                'secondaryDownloadCount':option.get('secondaryDownloadCount'),
                'secondaryAvailableCount':option.get('secondaryAvailableCount'),
                'secondaryUnavailableCount':option.get('secondaryUnavailableCount'),
                'catalogBandCount':option.get('catalogBandCount'),
                'calibratedCatalogBandCount':option.get('calibratedCatalogBandCount'),
                'pendingVerification':option.get('pendingVerification'),
                'availableBandCount':option.get('availableBandCount'),
                'calibratedAvailableBandCount':option.get('calibratedAvailableBandCount'),
                'expectedCalibratedBandCount':option.get('expectedCalibratedBandCount'),
                'missingCalibratedAvailableBands':option.get('missingCalibratedAvailableBands'),
                'fileGroups':option.get('fileGroups'),
                'optionIds':option.get('optionIds'),
                'bandItemCount':len(band_items),
                'bandItemSample':[
                    {'bandNumber':item.get('bandNumber'),'entityId':item.get('entityId'),
                     'selectedProductId':item.get('selectedProductId'),'downloadable':item.get('downloadable'),
                     'optionIds':item.get('optionIds')}
                    for item in (band_items[:8]+band_items[-8:] if len(band_items)>16 else band_items)
                ],
            })
        rows_summary.append({
            'sceneId':row.get('id'),'date':row.get('date'),'dataset':row.get('dataset'),
            'coverage':row.get('coverage'),'cloud':row.get('cloud'),'locationVerified':row.get('locationVerified'),
            'dateVerified':row.get('dateVerified'),'options':options,
        })
    state_summary={
        'status':state.get('status'),'progress':state.get('progress'),
        'completedFiles':state.get('completed_files'),'totalFiles':state.get('total_files'),
        'expectedCalibratedBandCount':state.get('expectedCalibratedBandCount'),
        'downloadedCalibratedBandCount':state.get('downloadedCalibratedBandCount'),
        'missingCalibratedBandNumbers':state.get('missingCalibratedBandNumbers'),
        'resolvedDownloadCount':state.get('resolvedDownloadCount'),
        'productVerification':state.get('productVerification'),
        'phase':state.get('phase'),
        'downloadRequestSummary':state.get('downloadRequestSummary'),
        'fileIntegrityVerified':state.get('fileIntegrityVerified'),
        'sceneCompletenessVerified':state.get('sceneCompletenessVerified'),
        'groupReports':state.get('groupReports'),'levelOutcomes':state.get('levelOutcomes'),
        'failedDownloads':state.get('failedDownloads') or state.get('requestFailed'),
        'errors':state.get('errors'),'processingWarnings':state.get('processing_warnings'),
        'files':[{
            'entityId':f.get('entityId'),'filename':f.get('filename'),'size':f.get('size'),
            'sha256':f.get('sha256'),'status':f.get('status'),'bandNumber':f.get('bandNumber'),
            'bandFileCount':f.get('band_file_count'),
        } for f in (state.get('files') or [])[:300]],
    }
    logs=[]
    for log_name in ('startup-diagnostic.log','startup.log'):
        log_path=home/log_name
        if log_path.is_file():
            try:
                lines=log_path.read_text(encoding='utf-8',errors='replace').splitlines()[-120:]
                logs.append({'file':log_name,'lines':_diagnostic_redact(lines)})
            except Exception:
                pass
    report={
        'reportVersion':'1.0','application':'GeoSat','applicationVersion':'1.0.14',
        'generatedAt':datetime.now().astimezone().isoformat(),
        'operatingSystem':platform.platform(),'pythonVersion':sys.version.split()[0],
        'platform':sys.platform,'searchDiagnostics':search_diag,'searchState':search_state,
        'sceneCount':len(hyperion_rows),'scenesIncludedInReport':len(rows_summary),
        'selectedScenes':state.get('selectedScenes') or [],'scenes':rows_summary,
        'lastDownload':_diagnostic_redact(state_summary),'logExcerpt':logs,
        'privacy':'Credentials, passwords, tokens, cookies, authorization headers and signed download URLs are excluded.',
    }
    content="GeoSat Hyperion Diagnostic Report — V1.0.14\n"
    content+="Generated: "+report['generatedAt']+"\n"
    content+="OS: "+report['operatingSystem']+"\n"
    content+="Python: "+report['pythonVersion']+"\n\n"
    content+="=== SEARCH STATE ===\n"+json.dumps(search_state,ensure_ascii=False,indent=2,default=str)+"\n\n"
    content+="=== SEARCH DIAGNOSTICS ===\n"+json.dumps(search_diag,ensure_ascii=False,indent=2,default=str)+"\n\n"
    content+="=== GROUPED SCENES ===\n"+json.dumps(rows_summary,ensure_ascii=False,indent=2,default=str)+"\n\n"
    content+="=== LAST DOWNLOAD ===\n"+json.dumps(_diagnostic_redact(state_summary),ensure_ascii=False,indent=2,default=str)+"\n\n"
    content+="=== SANITIZED LOG EXCERPT ===\n"+json.dumps(logs,ensure_ascii=False,indent=2,default=str)+"\n"
    content+="\nPRIVACY: No credentials, passwords, tokens, cookies, authorization headers or signed URLs are included.\n"
    # Persist one compact report in the user's local GeoSat diagnostics folder.
    diag_dir=home/'Diagnostics'
    diag_dir.mkdir(parents=True,exist_ok=True)
    filename='GeoSat_Diagnostic_Report_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.txt'
    report_path=diag_dir/filename
    atomic_bytes(report_path,content.encode('utf-8'))
    return {'filename':filename,'content':content,'saved':True,'searchState':search_state}


def api(op,p):
    global rows,query,root,state,last,emit_rows,emit_download_state,emit_download_stop,hyperion_rows,hyperion_download_state,hyperion_download_stop,last_hyperion_search_diagnostics
    last=time.time()
    if op=='localMapFeatures': return local_gpkg_features(p.get('bounds',[]),p.get('limit',5000))
    if op=='openMapUrl':
        from urllib.parse import urlparse
        url=str(p.get('url','')).strip()
        parsed=urlparse(url)
        if parsed.scheme not in ('http','https') or not parsed.netloc:
            raise ValueError('Invalid map URL')
        # Launch through the operating system's URL association on Windows.
        # ShellExecuteW opens the user's default browser and avoids embedded-WebView popup blocking.
        if os.name=='nt':
            try:
                result=c.windll.shell32.ShellExecuteW(None,'open',url,None,None,1)
                opened=int(result)>32
            except Exception:
                opened=False
        else:
            opened=bool(webbrowser.open_new_tab(url))
        return {'opened':bool(opened)}

    if op=='offlineMapStatus':
        with offline_lock: return dict(offline_state)
    if op=='offlineMapDownload':
        with offline_lock:
            if offline_state.get('status') in ('queued','downloading'): return dict(offline_state)
            if offline_state.get('status')=='ready' and Path(offline_state.get('path','')).is_file(): return dict(offline_state)
            offline_state.update(status='queued',progress=0,message='سيبدأ التنزيل',path='')
        threading.Thread(target=geofabrik_download,daemon=True).start()
        return dict(offline_state)
    if op=='link' and p['url'] in ['https://urs.earthdata.nasa.gov/profile','https://www.openstreetmap.org/copyright','https://ers.cr.usgs.gov/register','https://dataspace.copernicus.eu/']:
        browse(p['url']);return {}
    if op=='geometry':return edition.shapes(p)
    if op=='pause':
        state['paused']=not state.get('paused');return dict(state)
    if op=='jobs':return queue.list()
    if op=='resumeJob':
        entry=queue.read(p['id'])
        if entry['status']=='complete':raise ValueError('completed')
        return launch(entry['q'],entry['selected'],entry['pool'],entry)
    if op=='projects':
        return cfg.get('projects',[])
    if op=='saveProject':
        entry={k:p[k] for k in ('name','q','area','ids','merge','strict','replace','envi')}
        entry['alternatives']=max(5,min(50,int(p.get('alternatives',10))))
        entry['preflight']=p.get('preflight','headers')
        entry['probeLimit']=max(1,min(100,int(p.get('probeLimit',24))))
        entry['lineSpeed']=max(.1,min(10000,float(p.get('lineSpeed',20))))
        entry['rate']=0
        entry['qualityLevel']=p.get('qualityLevel','strict' if entry['strict'] else 'disabled')
        core.region(entry['area'])
        cfg['projects']=([entry]+[v for v in cfg.get('projects',[]) if v['name']!=entry['name']])[:40]
        core.write(prefs,cfg);return {}
    if op=='metadata':
        row=next((r for r in rows if r['id']==p.get('id')),None)
        if row is None:raise ValueError('empty')
        bands,meta=core.files(row['raw'],query['sensor'])
        return dict(summary={k:v for k,v in row.items() if k not in ('raw','foot')}, catalog=row['raw'], files=list(bands), metadata_files=list(meta), provider=query.get('provider'), product=query.get('product',query.get('sensor')))
    if op=='image':
        row=next(r for r in rows if r['id']==p['id'])
        token=''
        if query['sensor']=='a' or query.get('provider')=='hls':
            if not secret.is_file():raise ValueError('NASA')
            token=_get_nasa_token()
        return edition.sample(row,query,p,token)
    if op=='status':
        if state.get('busy') and time.monotonic()-edition.traffic.get('stamp',0)<3:return dict(state,**edition.traffic)
        return dict(state)
    if op=='stop':state['stop']=True;return {}
    if op=='open' and os.name=='nt':
        dest=Path(state.get('path',root))
        dest.mkdir(parents=True,exist_ok=True)
        os.startfile(str(dest));return {}
    if op=='hyperspectralSearch':
        token=_get_nasa_token() if secret.is_file() else ''
        result=hyperspectral.search_emit(p.get('area',{}),p.get('start'),p.get('end'),token,p.get('limit',50),p.get('product','emit_l2a'))
        emit_rows=hyper_review.annotate(result.get('rows',[]),p.get('area',{}),p.get('start'),p.get('end'))
        result['rows']=emit_rows
        try: emit_cache.write_text(json.dumps(emit_rows),encoding='utf-8')
        except OSError: pass
        return result
    if op=='emitPreflight':
        row=next((r for r in emit_rows if r.get('id')==p.get('id')),None)
        if row is None: raise ValueError('area')
        token=_get_nasa_token() if secret.is_file() else ''
        return hyper_review.preflight(row,token,lambda:emit_download_state.get('status')=='downloading')
    if op=='emitDownloadStatus':
        with emit_download_lock: return dict(emit_download_state)
    if op=='emitDownloadStop':
        emit_download_stop=True
        return {'stopping':True}
    if op=='emitDownload':
        if emit_download_state.get('status')=='downloading': raise ValueError('EMIT download is already running')
        ids=[str(x) for x in p.get('ids',[]) if isinstance(x,str)]
        if not ids: raise ValueError('Select at least one EMIT scene')
        selected=[r for r in emit_rows if str(r.get('id')) in ids]
        if len(selected)!=len(set(ids)): raise ValueError('Selected EMIT scene is not in the current verified search results; search again')
        token=_get_nasa_token() if secret.is_file() else ''
        if not token: raise ValueError('NASA Earthdata token missing; open Settings and connect NASA Earthdata first')
        # _get_nasa_token renews expiring JWT tokens when needed. Actual asset authorization
        # is checked by the downloader; a rejected token produces a specific NASA auth error.
        destination=root/'EMIT'
        with emit_download_lock:
            if emit_download_state.get('status')=='downloading':raise ValueError('EMIT download is already running')
            emit_download_stop=False
            emit_download_state={'status':'downloading','progress':0,'completed_files':0,'total_files':len(selected)*3,
                'message':'Starting EMIT product download','current_file':'','current_scene':'','current_folder':'','files':[],'errors':[],'file_bytes':0,'file_total_bytes':0,'active_files':{},'file_totals':{},'downloaded_bytes':0,'download_total_bytes':0,'speed_bps':0,'eta_seconds':None,'parallel_limit':3}
        thread=threading.Thread(target=_emit_download_worker,args=(selected,token,destination),daemon=True)
        try:thread.start()
        except Exception:
            with emit_download_lock:emit_download_state.update(status='failed',message='Could not start EMIT worker')
            raise
        return {'status':'downloading','total_files':len(selected)*3,'message':'EMIT download started'}
    if op=='emitOpenFolder':
        folder=Path(str(p.get('path') or emit_download_state.get('output_folder') or emit_download_state.get('current_folder') or root/'EMIT'))
        if not folder.exists(): raise ValueError('EMIT output folder does not exist yet')
        if os.name=='nt': os.startfile(str(folder))
        else: webbrowser.open(folder.as_uri())
        return {'opened':True}
    if op=='hyperionSearchStart':
        global hyperion_search_thread,hyperion_search_cancel
        params={'area':p.get('area',{}),'start':p.get('start'),'end':p.get('end'),
                'limit':max(1,min(int(p.get('limit') or 50),50000)),
                'levelPreference':p.get('levelPreference','auto'),'allIntersecting':bool(p.get('allIntersecting',False))}
        fingerprint=hashlib.sha256(json.dumps(params,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        search_id=secrets.token_hex(12)
        with hyperion_search_lock:
            if hyperion_search_state.get('status') in ('searching','stopping'):
                hyperion_search_cancel.set()
            hyperion_search_cancel=threading.Event()
            hyperion_rows.clear()
            last_hyperion_search_diagnostics={}
            try: hyperion_diag_cache.write_text('{}',encoding='utf-8')
            except OSError: pass
            hyperion_search_state.update(status='searching',searchId=search_id,stage='starting',message='Starting USGS Hyperion search',
                progress={},rows=[],error=None,fingerprint=fingerprint,searchParams=params,startedAt=datetime.now().isoformat(),finishedAt=None,result=None)
            try: hyperion_cache.write_text('[]',encoding='utf-8')
            except Exception: pass
            hyperion_search_thread=threading.Thread(target=_hyperion_search_worker,args=(search_id,params,hyperion_search_cancel),
                name='GeoSat-Hyperion-Search',daemon=True)
            hyperion_search_thread.start()
        return {'searchId':search_id,'status':'searching','fingerprint':fingerprint}
    if op=='hyperionSearchStatus':
        with hyperion_search_lock:
            return {k:(list(v) if k=='rows' else dict(v) if k=='progress' else v)
                    for k,v in hyperion_search_state.items() if k!='result'} | {'result':hyperion_search_state.get('result')}
    if op=='hyperionSearchStop':
        hyperion_search_cancel.set()
        with hyperion_search_lock:
            if hyperion_search_state.get('status')=='searching':
                hyperion_search_state.update(status='stopping',stage='stopping',message='Stopping Hyperion search')
        return {'stopping':True}
    if op=='hyperionSearch':
        result=_hyperion_scene_search(p.get('area',{}),p.get('start'),p.get('end'),p.get('limit',50),p.get('levelPreference','auto'),all_intersecting=bool(p.get('allIntersecting',False)))
        if result.get('dataset'):
            try:
                accounts=_load_provider_accounts();account=accounts.get('hyperion',{})
                account.update(verified=True,hyperionDatasetCount=int(result.get('datasetMatches') or account.get('hyperionDatasetCount') or 0),downloadPermission=bool(result.get('downloadPermission')),hyperionDatasetAlias=result.get('dataset'),hyperionDatasetAliases=result.get('datasets') or [result.get('dataset')])
                accounts['hyperion']=account;_save_provider_accounts(accounts)
            except Exception: pass
        hyperion_rows=result.get('rows',[])
        last_hyperion_search_diagnostics=result.get('diagnostics') or {}
        try: hyperion_diag_cache.write_text(json.dumps(last_hyperion_search_diagnostics,ensure_ascii=False),encoding='utf-8')
        except Exception: pass
        try: (home/'hyperion_search_cache_v113.json').write_text(json.dumps(hyperion_rows),encoding='utf-8')
        except OSError: pass
        return result
    if op=='hyperionDiagnosticReport': return _hyperion_diagnostic_report()
    if op=='hyperionDownloadStatus':
        with hyperion_download_lock: return dict(hyperion_download_state)
    if op=='hyperionDownloadStop':
        hyperion_download_stop=True
        return {'stopping':True}
    if op=='hyperionOpenFolder':
        target=Path(str(p.get('path') or hyperion_download_state.get('output_folder') or root/'Hyperion'))
        if not target.exists(): raise ValueError('Hyperion output folder does not exist yet')
        if os.name=='nt': os.startfile(str(target))
        else: webbrowser.open(target.as_uri())
        return {'opened':True}
    if op=='hyperionDownload':
        _ensure_usgs_m2m()
        permissions=_usgs_m2m_request('permissions')
        if not any('download' in name for name in _permission_names(permissions)):
            raise ValueError('usgs_m2m_download_permission')
        selected_ids=[str(x) for x in p.get('ids',[]) if isinstance(x,str)]
        choices=p.get('productChoices') or {}
        if not selected_ids: raise ValueError('empty')
        selected=[]
        for scene_id in selected_ids:
            row=next((r for r in hyperion_rows if str(r.get('id') or r.get('entityId'))==scene_id),None)
            if row is None: raise ValueError('Hyperion scene is not in the current search results; search again')
            if not row.get('locationVerified') or not row.get('dateVerified'):
                raise ValueError('Hyperion scene location/date is unverified; search again')
            chosen=dict(row);chosen['selectedProductId']=str(choices.get(scene_id) or '')
            if not any(str(o.get('id'))==chosen['selectedProductId'] and o.get('spectral')
                       and (o.get('available') or o.get('pendingVerification')) for o in row.get('options',[])):
                raise ValueError('Select a valid Hyperion catalog band set')
            selected.append(chosen)
        if hyperion_download_state.get('status')=='downloading': raise ValueError('Hyperion download is already running')
        label='GeoSat-Hyperion-'+secrets.token_hex(8)
        with hyperion_download_lock:
            if hyperion_download_state.get('status')=='downloading':raise ValueError('Hyperion download is already running')
            hyperion_download_stop=False
            initial_total=sum(
                int(next((o.get('availableBandCount') for o in (scene.get('options') or [])
                          if str(o.get('id'))==str(scene.get('selectedProductId'))),0) or 0) or 198
                for scene in selected
            )
            hyperion_download_state={'status':'downloading','progress':0,'completed_files':0,'total_files':initial_total,
                'phase':'product_verification','message':'Checking selected Hyperion product options with USGS M2M','files':[],'errors':[],'downloaded_bytes':0,
                'download_total_bytes':0,'speed_bps':0,'eta_seconds':None,'current_file':'','current_scene':'','active_files':{},
                'output_folder':str(root/'Hyperion'),'parallel_limit':1,'label':label,
                'selectedScenes':[{'sceneId':s.get('id') or s.get('entityId'),
                                   'processingLevel':s.get('selectedProductId'),
                                   'availableBandCount':next((o.get('availableBandCount') for o in (s.get('options') or [])
                                                              if str(o.get('id'))==str(s.get('selectedProductId'))),0)}
                                  for s in selected]}
        processing_options={
            'bandNumberPrefix':bool(p.get('bandNumberPrefix',True)),
            'spectralTypePrefix':bool(p.get('spectralTypePrefix',True)),
            'qualityScreening':bool(p.get('qualityScreening',False)),
            'qualityLevel':str(p.get('qualityLevel') or 'basic') if str(p.get('qualityLevel') or 'basic') in ('basic','standard','advanced') else 'basic',
            'qualityFilenameStatus':bool(p.get('qualityFilenameStatus',False)),
            'qualityReport':bool(p.get('qualityReport',True)),
        }
        try:threading.Thread(target=_hyperion_download_worker,args=(selected,root/'Hyperion',label,processing_options),daemon=True).start()
        except Exception:
            with hyperion_download_lock:hyperion_download_state.update(status='failed',message='Could not start Hyperion worker')
            raise
        return {'status':'downloading','total_files':initial_total,'message':'Hyperion band-set download request submitted'}
    if op=='testNasaToken':
        token=str(p.get('token','')).strip()
        if not token and secret.is_file(): token=_get_nasa_token()
        if not token: raise ValueError('nasa_auth')
        try:
            return _nasa_renew_token(token)
        except Exception as exc:
            try:
                accounts=_load_provider_accounts();emit=accounts.get('emit',{})
                if not isinstance(emit,dict):emit={}
                emit.update(verified=False,lastTestError=str(exc)[:180],lastTestAt=datetime.now().isoformat())
                accounts['emit']=emit
                if os.name=='nt':_save_provider_accounts(accounts)
            except Exception:pass
            raise
    if op=='testHyperionM2M':
        username=str(p.get('username','')).strip()
        token=str(p.get('token','')).strip()
        if not username or not token:
            saved=_load_provider_accounts().get('hyperion',{})
            username=username or saved.get('username','')
            token=token or saved.get('token','')
        if not username or not token: raise ValueError('usgs_m2m_auth')
        try:
            return _usgs_m2m_login(username,token,True)
        except Exception as exc:
            try:
                accounts=_load_provider_accounts();entry=accounts.get('hyperion',{})
                if not isinstance(entry,dict):entry={}
                entry.update(verified=False,downloadPermission=None,lastTestError=str(exc)[:180],lastTestAt=datetime.now().isoformat())
                accounts['hyperion']=entry
                if os.name=='nt':_save_provider_accounts(accounts)
            except Exception:pass
            _usgs_m2m['api_key']=None
            _usgs_m2m['username']=None
            raise
    if op=='settings':
        if p.get('pick') and os.name=='nt':
            root=folder() or root
            cfg['folder']=str(root)
        if 'lang' in p:cfg['lang']=p['lang']
        if 'dark' in p:cfg['dark']=bool(p['dark'])
        if p.get('token'):
            if os.name!='nt':raise ValueError('NASA')
            atomic_bytes(secret,vault(str(p['token']).strip().encode(),True))
        if p.get('forget'):
            secret.unlink(missing_ok=True)
        if os.name!='nt' and any(k in p for k in ('providerAccounts','cdseUser','cdsePass','usgsUser','usgsPass','forgetAccounts','forgetHyperion','forgetCdse','forgetUsgs')):
            raise ValueError('Accounts require Windows DPAPI')

        saved_accounts=_load_provider_accounts()
        if not isinstance(saved_accounts,dict):saved_accounts={}
        # The old "clear hyperspectral accounts" action must not erase the
        # separately saved Landsat or Copernicus login.
        if p.get('forgetAccounts'):
            for provider in ('enmap','prisma','emit','hyperion','desis'):
                saved_accounts.pop(provider,None)
            _usgs_m2m['api_key']=None
            _usgs_m2m['username']=None
        if p.get('forgetHyperion'):
            saved_accounts.pop('hyperion',None)
            _usgs_m2m['api_key']=None
            _usgs_m2m['username']=None
        if p.get('forget'):
            emit=saved_accounts.get('emit',{})
            if isinstance(emit,dict):
                emit.pop('verified',None);emit.pop('expiration',None);emit.pop('lastTestError',None);emit.pop('lastTestAt',None)
                saved_accounts['emit']=emit

        # Persist USGS LandsatLook and Copernicus credentials in the same
        # DPAPI-protected per-Windows-user vault. Blank password fields keep
        # the previous secret; a changed username can be saved independently.
        for provider,user_key,pass_key,forget_key in (
            ('usgs','usgsUser','usgsPass','forgetUsgs'),
            ('cdse','cdseUser','cdsePass','forgetCdse'),
        ):
            if p.get(forget_key):
                saved_accounts.pop(provider,None)
                if provider=='usgs':usgs.set_credentials('','')
                else:cdse.set_credentials('','')
                continue
            entry=saved_accounts.get(provider,{})
            if not isinstance(entry,dict):entry={}
            user=str(p.get(user_key) or '').strip()
            password=str(p.get(pass_key) or '')
            if user:entry['username']=user
            if password:entry['password']=password
            if entry.get('username') and entry.get('password'):
                saved_accounts[provider]=entry
                if provider=='usgs':usgs.set_credentials(entry['username'],entry['password'])
                else:cdse.set_credentials(entry['username'],entry['password'])
            elif provider in saved_accounts:
                saved_accounts[provider]=entry

        if p.get('providerAccounts'):
            accounts=p['providerAccounts']
            if not isinstance(accounts,dict):raise ValueError('Invalid accounts')
            for provider,fields in accounts.items():
                if provider not in ('enmap','prisma','hyperion','desis'):
                    continue
                if not isinstance(fields,dict):continue
                entry=saved_accounts.get(provider,{})
                if not isinstance(entry,dict):entry={}
                user=str(fields.get('username') or '').strip()
                password=str(fields.get('password') or '')
                token=str(fields.get('token') or '').strip()
                previous_user=str(entry.get('username') or '')
                if user:entry['username']=user
                if password:entry['password']=password
                if token:entry['token']=token
                if provider=='hyperion':
                    if user and previous_user and user!=previous_user and not token:
                        entry['verified']=False
                        entry['downloadPermission']=None
                        entry.pop('datasetCount',None)
                        entry.pop('hyperionDatasetCount',None)
                        _usgs_m2m['api_key']=None
                        _usgs_m2m['username']=None
                    if entry.get('username') and entry.get('token'):
                        saved_accounts[provider]=entry
                elif (entry.get('username') and entry.get('password')) or entry.get('token'):
                    saved_accounts[provider]=entry

        if os.name=='nt':
            _save_provider_accounts(saved_accounts)
        # Ensure sessions use the just-saved credentials immediately.
        landsat=saved_accounts.get('usgs',{})
        if landsat.get('username') and landsat.get('password'):
            usgs.set_credentials(landsat['username'],landsat['password'])
        copernicus=saved_accounts.get('cdse',{})
        if copernicus.get('username') and copernicus.get('password'):
            cdse.set_credentials(copernicus['username'],copernicus['password'])
        core.write(prefs,cfg)

        def public_account(entry):
            entry=entry if isinstance(entry,dict) else {}
            return {
                'saved':bool((entry.get('username') and (entry.get('password') or entry.get('token'))) or entry.get('token')),
                'username':str(entry.get('username') or ''),
                'hasPassword':bool(entry.get('password')),
                'hasToken':bool(entry.get('token')),
                'verified':bool(entry.get('verified')),
                'expiration':entry.get('expiration'),
                'datasetCount':entry.get('datasetCount'),
                'hyperionDatasetCount':entry.get('hyperionDatasetCount'),
                'downloadPermission':entry.get('downloadPermission'),
                'hyperionDatasetAlias':entry.get('hyperionDatasetAlias'),
                'lastTestError':str(entry.get('lastTestError') or '')[:180],
                'lastTestAt':entry.get('lastTestAt'),
            }
        return dict(
            dark=cfg.get('dark',False),lang=cfg.get('lang','ar'),path=str(root),
            saved=secret.is_file(),
            nasaVerified=bool(saved_accounts.get('emit',{}).get('verified')),
            nasaExpiration=saved_accounts.get('emit',{}).get('expiration'),
            nasaLastTestError=str(saved_accounts.get('emit',{}).get('lastTestError') or '')[:180],
            usgsSaved=bool(landsat.get('username') and landsat.get('password')),
            usgsUser=str(landsat.get('username') or ''),
            cdseSaved=bool(copernicus.get('username') and copernicus.get('password')),
            cdseUser=str(copernicus.get('username') or ''),
            providerAccounts={k:public_account(v) for k,v in saved_accounts.items()},
        )
    if op=='import':return core.load_area(p['name'],p['data'])
    if op=='search':
        data,count,diagnostics=core.search(p,include_diagnostics=True)
        rows,query=data,p
        return dict(count=count,diagnostics=diagnostics,rows=[{k:v for k,v in row.items() if k!='raw'} for row in rows])
    selected=[r for r in rows if r['id'] in p['ids']]
    if not selected:raise ValueError('empty')
    if op=='preflight':
        token=''
        if (query['sensor']=='a' or query.get('provider')=='hls') and secret.is_file():token=_get_nasa_token()
        return preflight.inspect(selected,query,token,p.get('level','catalog'),p.get('limit',24))
    if op=='coverage':
        a=core.region(query['area'])
        return dict(cover=round(100*a.intersection(unary_union([shape(r['foot']) for r in selected])).area/a.area,3))
    if op!='run':raise ValueError('busy')
    q=dict(query,merge=p['merge'] and query['mode']!='meta')
    level=p.get('qualityLevel','strict' if p.get('strict') else 'disabled')
    if level not in ('disabled','fast','balanced','strict'):level='fast'
    q.update(comprehensive_raster=bool(p.get('comprehensiveRaster',False)),envi=p.get('envi',''),strict=level=='strict',quality_level=level,replace=bool(p.get('replace')),alternatives=max(5,min(50,int(p.get('alternatives',10)))))
    return launch(q,selected,rows)

def launch(q,selected,pool,entry=None):
    global state
    with launch_lock:
        if state.get('busy'):raise ValueError('busy')
        token=''
        if (q['sensor']=='a' or q.get('provider')=='hls') and q['mode']!='meta':
            if not secret.is_file():raise ValueError('NASA')
            token=_get_nasa_token()
        elif (q['sensor']=='a' or q.get('provider')=='hls') and secret.is_file():token=_get_nasa_token()
        if q['mode']!='meta' and q.get('provider')=='cdse' and not cdse.credentials:raise ValueError('cdse_auth')
        if q['mode']!='meta' and q.get('provider')=='usgs' and not usgs.credentials:raise ValueError('usgs_auth')
        dest=root/datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        if entry is None:entry=queue.create(q,selected,pool,dest)
        queue.start(entry,dest)
        state=dict(busy=True,path=str(dest),done=0,errors=0,total=1,jobId=entry['id'],attempt=len(entry['attempts']))
        edition.rate=0;edition.traffic.clear()
    def job():
        try:
            if q['strict'] and q['sensor']=='a' and q.get('product','AST_L1T')=='AST_L1T' and core.wants_swir(q):
                quality.screen(q,selected,pool,dest,token,state)
            elif (q['strict'] or q['quality_level']=='balanced' or (q['replace'] and q['merge'])) and q['sensor'] in ('s2','l','mx','a') and q['mode']!='meta':
                try:
                    if not q['strict'] and q['sensor']=='l' and len({r['raw']['properties'].get('platform',r['id'][:4]) for r in selected})>1:raise ValueError('mixed_platforms')
                    quality.grid(core.region(q['area']))
                except ValueError as ex:
                    if q['strict'] or str(ex) not in ('large','small','mixed_platforms'):raise
                    state['recovery']={'reason':'mixed_platforms' if str(ex)=='mixed_platforms' else 'grid_limit','coverage':None}
                    core.run(q,selected,dest,token,state)
                else:edition.screening(q,selected,pool,dest,token,state)
            else:core.run(q,selected,dest,token,state)
            if state.get('recovery',{}).get('reason') not in (None,'complete') and not state.get('errors'):
                state['warnings']=list(dict.fromkeys(state.get('warnings',[])+['Coverage recovery did not reach complete coverage']))
            if dest.exists():
                core.write(dest/'Project.geosat',dict(q=q,ids=[r['id'] for r in selected],downloaded_ids=state.get('recovery',{}).get('selected',[r['id'] for r in selected]),version='0.7.0'))
        except InterruptedError:state['cancelled']=True
        except Exception as e:
            traceback.print_exc()
            state.update(failed=True,issues=[type(e).__name__+': '+str(e)[:180]])
        finally:
            try:queue.finish(entry,state)
            except Exception:traceback.print_exc();state['warnings']=state.get('warnings',[])+['Could not save job status']
            state['busy']=False
    threading.Thread(target=job).start()
    return dict(state)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def send(self,b,mime,code=200):
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(b)))
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','strict-origin-when-cross-origin')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https://tile.openstreetmap.org https://server.arcgisonline.com https://services.arcgisonline.com; connect-src 'self' https://overpass-api.de https://overpass.private.coffee https://maps.mail.ru; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers();self.wfile.write(b)
    def do_GET(self):
        name=self.path[1:] or 'index.html'
        ext=name.rsplit('.',1)[-1]
        if name not in ('index.html','app.js','style.css','leaflet.js','leaflet.css','logo.svg','map_index.json'):return self.send_error(404)
        self.send((ui/name).read_bytes(),dict(html='text/html; charset=utf-8',css='text/css',js='application/javascript',svg='image/svg+xml',json='application/geo+json; charset=utf-8')[ext])
    def do_POST(self):
        global active_api_requests
        if self.headers.get('Origin')!=origin or self.headers.get('X-GeoSat')!=key:return self.send_error(403)
        length=self.headers.get('Content-Length','')
        if not length.isascii() or not length.isdigit() or len(length)>8:return self.send_error(400)
        length=int(length)
        if length>12000000:return self.send_error(413)
        self.connection.settimeout(30)
        try:
            body=self.rfile.read(length)
            if len(body)!=length:return self.send_error(400)
            payload=json.loads(body)
            if not isinstance(payload,dict):return self.send_error(400)
        except (ValueError,OSError):return self.send_error(400)
        with active_api_lock:active_api_requests+=1
        try:out=api(self.path[1:],payload)
        except Exception as e:
            if isinstance(e,OSError) and getattr(e,'errno',None)==28:err='disk_space'
            elif self.path=='/hyperspectralSearch':
                err=str(e)[:220] if isinstance(e,(ValueError,requests.RequestException)) else 'EMIT search failed'
            else:
                err=str(e) if isinstance(e,ValueError) and str(e) in ('area','date','NASA','busy','empty','cdse_auth','usgs_auth','completed','nasa_auth','usgs_m2m_auth','usgs_m2m_api') else 'network' if self.path=='/search' else 'area' if self.path=='/import' else 'error'
            out={'error':err}
        finally:
            with active_api_lock:active_api_requests-=1
        self.send(json.dumps(out).encode(),'application/json')

active_api_requests=0
active_api_lock=threading.Lock()

def application_active():
    return bool(active_api_requests or state.get('busy') or
        hyperion_download_state.get('status')=='downloading' or
        emit_download_state.get('status')=='downloading' or
        hyperion_search_state.get('status') in ('searching','stopping') or
        (hyperion_search_thread is not None and hyperion_search_thread.is_alive()) or
        offline_state.get('status') in ('queued','downloading'))

def main():
    global origin,last
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    origin='http://127.0.0.1:'+str(server.server_port)
    url=origin+'/#'+key
    if '--self-test' in sys.argv:
        import verify
        verify.test()
        assert (ui/'app.js').is_file()
        (home/'self-test.txt').write_text('PASS '+str(datetime.now()))
        return
    if '--dev' in sys.argv:print(url,flush=True)
    else:
        print('Starting local service; opening browser',flush=True)
        browse(url,True)
        ready_file=os.environ.get('GEOSAT_READY_FILE')
        if ready_file:
            try:Path(ready_file).write_text('READY '+datetime.now().isoformat(),encoding='utf-8')
            except OSError:pass
    last=time.time();server.timeout=1
    while time.time()-last<150 or application_active():server.handle_request()
if __name__=='__main__':main()
