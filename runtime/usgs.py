"""Free USGS LandsatLook HTTPS access; no AWS requester-pays paths.
Credentials are kept only in process memory. TLS certificate verification remains enabled.
"""
import threading,re
from html.parser import HTMLParser
from urllib.parse import urljoin,urlparse
import requests
BASE='https://landsatlook.usgs.gov/stac-server'
credentials=None
_lock=threading.RLock()
_cookies=None

def invalidate():
    global _cookies
    with _lock:_cookies=None

def set_credentials(user,password):
    global credentials,_cookies
    with _lock:
        credentials=(user.strip(),password) if user.strip() and password else None
        _cookies=None

class Form(HTMLParser):
    def __init__(self):super().__init__();self.forms=[];self.current=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='form':self.current=[a.get('action',''),{},None,None];self.forms.append(self.current)
        elif tag=='input' and self.current is not None and a.get('name'):
            name=a['name'];typ=a.get('type','text').lower()
            if typ=='hidden':self.current[1][name]=a.get('value','')
            elif typ=='password':self.current[3]=name
            elif typ in ('text','email') and self.current[2] is None:self.current[2]=name
    def handle_endtag(self,tag):
        if tag=='form':self.current=None

def session(url):
    global _cookies
    if urlparse(url).hostname!='landsatlook.usgs.gov':raise ValueError('USGS host')
    with _lock:
        client=requests.Session()
        if _cookies is not None:client.cookies.update(_cookies);return client
        if not credentials:raise ValueError('USGS account required')
        # Follow the official asset login flow, never send credentials to another host.
        with client.get(url,stream=True,timeout=(10,30)) as r:
            r.raise_for_status();login=r.url
            if 'text/html' not in r.headers.get('Content-Type','').lower():
                _cookies=client.cookies.copy();return client
            if urlparse(login).hostname!='ers.cr.usgs.gov':raise ValueError('USGS login unavailable')
            form=Form();form.feed(r.text)
        f=next((x for x in form.forms if x[2] and x[3]),None)
        if not f:raise ValueError('USGS login form changed')
        action=urljoin(login,f[0])
        if urlparse(action).scheme!='https' or urlparse(action).hostname!='ers.cr.usgs.gov':raise ValueError('USGS login host')
        payload=dict(f[1]);payload[f[2]],payload[f[3]]=credentials
        with client.post(action,data=payload,stream=True,timeout=(10,30),allow_redirects=False) as r:
            r.raise_for_status();location=r.headers.get('Location')
        if location:
            target=urljoin(action,location)
            if urlparse(target).scheme!='https' or urlparse(target).hostname not in ('ers.cr.usgs.gov','landsatlook.usgs.gov'):raise ValueError('USGS login redirect')
            with client.get(target,stream=True,timeout=(10,30)) as r:r.raise_for_status()
        with client.get(url,stream=True,timeout=(10,30)) as r:
            r.raise_for_status()
            if 'text/html' in r.headers.get('Content-Type','').lower():raise ValueError('USGS login failed')
        _cookies=client.cookies.copy();return client

class SearchResults(list):
    """List-compatible STAC results with safe, non-secret search diagnostics."""
    def __init__(self, values=(), diagnostics=None):
        super().__init__(values)
        self.diagnostics = diagnostics or {}


def _norm(value):
    return re.sub(r'[^a-z0-9]+', '', str(value or '').casefold())


def matches_mission(feature, mission, product='l1'):
    """Match Landsat mission from STAC platform or stable product/scene IDs.

    Some LandsatLook items omit ``platform`` or use a different spelling than
    the STAC query extension expects.  The product/scene ID prefixes are the
    authoritative fallback (LC08, LC09, LE07, LT04/05, LM01..05).
    """
    mission = str(mission or 'any').strip().lower()
    if mission in ('', 'any', 'all'):
        return True
    props = feature.get('properties') or {}
    candidates = [
        feature.get('id'), props.get('platform'), props.get('landsat:scene_id'),
        props.get('landsat:product_id'), props.get('landsat:product_id_l1'),
        props.get('landsat:collection_category'), props.get('constellation'),
    ]
    # A platform value is more reliable than product-prefix inference.
    normalized = [_norm(v) for v in candidates if v not in (None, '')]
    platform_value = _norm(props.get('platform'))
    target = 'landsat' + mission
    if platform_value.startswith('landsat'):
        return target in platform_value
    if any(target in value for value in normalized):
        return True
    prefix_by_mission = {
        '1': ('LM01',), '2': ('LM02',), '3': ('LM03',),
        '4': ('LM04',) if product == 'mss' else ('LT04',),
        '5': ('LM05',) if product == 'mss' else ('LT05',),
        '7': ('LE07',), '8': ('LC08',), '9': ('LC09',),
    }
    prefixes = prefix_by_mission.get(mission)
    if not prefixes:
        return True
    for value in normalized:
        compact = value.upper()
        if any(compact.startswith(prefix) for prefix in prefixes):
            return True
    # Do not discard an otherwise valid item merely because the provider
    # omitted all mission-identifying fields.  The caller marks it unknown.
    has_mission_evidence = any(
        any(token in value for token in ('landsat', 'lc08', 'lc09', 'le07', 'lt04', 'lt05', 'lm01', 'lm02', 'lm03', 'lm04', 'lm05'))
        for value in normalized
    )
    return not has_mission_evidence


def _safe_search_url(url):
    parsed = urlparse(url)
    return parsed.scheme == 'https' and parsed.hostname == 'landsatlook.usgs.gov'


def search(bb, t, limit, ls, product='l1', intersects=None):
    """Search USGS LandsatLook STAC with mission-safe client filtering.

    A server-side ``platform=landsat-N`` filter can produce false zero-hit
    searches when the catalog represents the platform as LANDSAT_N or omits
    the property. Search spatially/temporally first, then resolve the mission
    from platform and stable Landsat product IDs.
    """
    limit = max(1, min(50000, int(limit)))
    mission = str(ls or 'any')
    page_size = 100
    candidate_cap = limit if mission.lower() in ('', 'any', 'all') else min(100000, max(100, limit * 8))
    initial_body = {'collections': ['landsat-c2l1'], 'datetime': '/'.join(t), 'limit': page_size}
    # Use the catalog's broadly supported bbox query to avoid false zero-hit
    # responses from optional geometry-intersection implementations. GeoSat
    # performs the exact AOI polygon intersection locally after retrieval.
    initial_body['bbox'] = [float(x) for x in bb.split(',')]

    url = BASE + '/search'
    method = 'POST'
    body = initial_body
    candidates, seen = [], set()
    number_matched = None
    pages = 0
    max_pages = max(1, (candidate_cap + page_size - 1) // page_size + 2)
    for _ in range(max_pages):
        if not _safe_search_url(url):
            raise ValueError('USGS STAC pagination host rejected')
        if method == 'POST':
            response = requests.post(url, json=body, timeout=(15, 60))
        elif method == 'GET':
            response = requests.get(url, timeout=(15, 60))
        else:
            raise ValueError('USGS STAC returned an unsupported pagination method')
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get('features', []), list):
            raise ValueError('USGS STAC returned an invalid FeatureCollection')
        pages += 1
        if number_matched is None:
            try: number_matched = int(payload.get('numberMatched'))
            except (TypeError, ValueError): number_matched = None
        for feature in payload.get('features', []):
            if not isinstance(feature, dict):
                continue
            ident = str(feature.get('id') or '')
            if ident and ident not in seen:
                seen.add(ident)
                candidates.append(feature)
        matched = [f for f in candidates if matches_mission(f, mission, product)]
        if len(matched) >= limit or len(candidates) >= candidate_cap:
            break
        next_link = next((link for link in payload.get('links', []) if link.get('rel') == 'next'), None)
        if not next_link or not next_link.get('href'):
            break
        url = urljoin(url, next_link['href'])
        if not _safe_search_url(url):
            raise ValueError('USGS STAC pagination host rejected')
        method = str(next_link.get('method') or 'GET').upper()
        body = next_link.get('body') or body

    matched = [f for f in candidates if matches_mission(f, mission, product)][:limit]
    out = []
    for feature in matched:
        assets = feature.get('assets') or {}
        safe_assets = {}
        for key, asset in assets.items():
            href = asset.get('href', '') if isinstance(asset, dict) else ''
            parsed = urlparse(href)
            if parsed.scheme == 'https' and parsed.hostname == 'landsatlook.usgs.gov':
                safe_assets[key] = asset
        clean_feature = dict(feature)
        clean_feature['assets'] = safe_assets
        out.append(clean_feature)

    unknown = 0
    for feature in candidates:
        properties = feature.get('properties') or {}
        platform = _norm(properties.get('platform'))
        scene_id = str(properties.get('landsat:scene_id') or feature.get('id') or '').upper()
        if not platform.startswith('landsat') and not re.match(r'^(?:LC0[89]|LE07|LT0[45]|LM0[1-5])', scene_id):
            unknown += 1
    diagnostics = {
        'collection': 'landsat-c2l1',
        'candidateCount': len(candidates),
        'catalogMatched': number_matched if number_matched is not None else len(candidates),
        'missionMatched': len(matched),
        'missionUnknown': unknown,
        'pagesRead': pages,
        'mission': mission,
        'product': product,
        'candidateCapReached': len(candidates) >= candidate_cap and len(matched) < limit,
    }
    return SearchResults(out, diagnostics)
