"""Conservative ASTER L1T SWIR screening. No mineral classification."""
import json,re,math,tempfile,html,csv
from pathlib import Path
import numpy as np
import rasterio as rio
from rasterio.features import geometry_mask
from rasterio.warp import transform_geom,transform_bounds,reproject
from rasterio.transform import from_origin
from shapely.geometry import mapping
import core
KEYS=['B0'+str(i) for i in range(4,10)]
def grid(area):
    lon,lat=area.centroid.coords[0]
    crs='EPSG:'+str((32600 if lat>=0 else 32700)+min(60,int((lon+180)//6)+1))
    w,s,e,n=transform_bounds('EPSG:4326',crs,*area.bounds)
    w=math.floor(w/30)*30;n=math.ceil(n/30)*30
    dims=math.ceil((n-s)/30),math.ceil((e-w)/30)
    if math.prod(dims)>25000000:raise ValueError('large')
    aff=from_origin(w,n,30,30)
    inside=geometry_mask([transform_geom('EPSG:4326',crs,mapping(area))],dims,aff,invert=True)
    if not inside.any():raise ValueError('small')
    return crs,aff,inside

def corr(x,y):
    if x.size<32 or not x.std() or not y.std():return None
    return round(float(np.corrcoef(x,y)[0,1]),4)

def inspect(paths,area,out,check=lambda:None):
    crs,aff,inside=grid(area)
    layers=[];stats={};common=inside.copy();mask=inside.copy()
    for key in KEYS:
        check()
        with rio.open(paths[key]) as d:
            if d.count!=1 or d.dtypes[0]!='uint8' or not d.crs:raise ValueError('format')
            a=np.zeros(inside.shape,'uint8')
            reproject(rio.band(d,1),a,dst_crs=crs,dst_transform=aff,src_nodata=0,dst_nodata=0)
        good=inside&(a>0);common&=good;mask&=good&(a<255)
        v=a[good];layers.append(a)
        stats[key]=dict(valid_pct=round(100*good.sum()/inside.sum(),4),sat_pct=round(100*float((v==255).mean()),3) if v.size else None,levels=int(np.count_nonzero(np.bincount(v))),span=int(np.ptp(v)) if v.size else 0)
    pct=lambda m:round(100*float(m.sum()/inside.sum()),4)
    result=dict(bands=stats,common=pct(common),usable=pct(mask),pixels=int(inside.sum()),critical=[],warnings=[],status='unverified',windows=0)
    if mask.sum()<1024:return result,mask
    ys,xs=np.where(mask);stride=max(1,len(ys)//60000)
    y,x=ys[::stride],xs[::stride]
    vals=[a[y,x].astype(float) for a in layers]
    valid=(x+1<mask.shape[1]);x=x[valid];y=y[valid];v=mask[y,x+1];x=x[v];y=y[v]
    grads=[a[y,x+1].astype(float)-a[y,x] for a in layers]
    result['correlations']={k:[corr(vals[i],z) for z in vals] for i,k in enumerate(KEYS)}
    points=[]
    for j in np.linspace(0,len(ys)-1,min(len(ys),2048),dtype=int):
        yy,xx=int(ys[j])-16,int(xs[j])-16
        if yy>=0 and xx>=0 and yy+32<=mask.shape[0] and xx+32<=mask.shape[1] and mask[yy:yy+32,xx:xx+32].all():points.append((yy,xx))
    points=list(dict.fromkeys(points));points=points[::max(1,math.ceil(len(points)/120))]
    result['windows']=len(points)
    h=np.hanning(32);f=np.fft.fftfreq(32)*32;high=np.hypot(f[:,None],f)>4.5
    for i,(k,a) in enumerate(zip(KEYS,layers)):
        check();s=stats[k];r=result['correlations'][k][i-1 if i else 1];g=corr(grads[i],grads[i-1 if i else 1])
        s.update(neighbor_r=r,gradient_r=g,sd=round(float(vals[i].std()),3))
        if s['sat_pct']>5 or s['levels']<3:result['critical'].append(k+' range')
        elif s['sat_pct']>0.1:result['warnings'].append(k+' saturation')
        if not points:continue
        u=np.stack([a[j:j+32,l:l+32] for j,l in points]).astype(float)
        u-=u.mean((1,2),keepdims=True)
        p=abs(np.fft.fft2(u*h[:,None]*h))**2*high
        p/=np.maximum(p.sum((1,2),keepdims=True),1e-12)
        peak=np.median(p,0)*(np.hypot(f[:,None],f)>8);j,l=np.unravel_index(peak.argmax(),peak.shape)
        power=100*np.median(p[:,2:5,14:16].sum((1,2))+p[:,-4:-1,17:19].sum((1,2)))
        s.update(periodic_pct=round(float(power),3),peak_pct=round(float(100*peak.max()),3),peak_bin=[int(f[j]),int(f[l])],local_sd=round(float(np.median(u.std((1,2)))),3))
        if power>15 or peak.max()>.06:result['critical'].append(k+' FFT')
        elif power>2 or peak.max()>.015:result['warnings'].append(k+' FFT')
        if r is not None and abs(r)<.25 and g is not None and abs(g)<.18 and (s['levels']<25 or power>3):result['critical'].append(k+' decorrelation')
        if i:
            ref=np.stack([layers[i-1 if i else 1][j:j+32,l:l+32] for j,l in points]).astype(float)
            ref-=ref.mean((1,2),keepdims=True)
            z=np.fft.fft2(ref*h[:,None]*h)*np.conj(np.fft.fft2(u*h[:,None]*h))
            phase=np.fft.ifft2(z/np.maximum(abs(z),1e-8)).real.mean(0)
            shift=np.unravel_index(phase.argmax(),phase.shape)
            s['shift_px']=[int(f[t]) for t in shift]
            if max(map(abs,s['shift_px']))>0 and phase.max()>.1:result['warnings'].append(k+' shift')
    result['status']='reject' if result['critical'] else 'unverified' if len(points)<5 else 'review' if result['warnings'] else 'partial' if result['usable']<100 else 'pass'
    if out:
        with rio.open(out,'w',driver='GTiff',count=1,width=mask.shape[1],height=mask.shape[0],transform=aff,crs=crs,dtype='uint8',nodata=0,compress='deflate') as d:d.write(mask.astype('uint8'),1)
    return result,mask

def save(dest,state,results):
    core.write(dest/'Quality.json',results)
    with (dest/'Quality.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f);w.writerow(['Scene','Decision','Common %','Valid unsaturated %','Band','Valid %','Levels','SD','FFT %','Neighbor r','Gradient r','Shift px'])
        for r in results:
            for k,s in r.get('bands',{}).items():w.writerow([r['id'],r['status'],r['common'],r['usable'],k]+[s.get(t) for t in ['valid_pct','levels','sd','periodic_pct','neighbor_r','gradient_r','shift_px']])
    state['screen']=[{k:v for k,v in r.items() if k not in ('bands','correlations')} for r in results]

def local(folder,area,dest,state):
    paths={}
    for p in folder.iterdir():
        m=re.search(r'(?:^|_)B0?([4-9])\.tiff?$',p.name,re.I)
        if m:
            key='B0'+m[1]
            if key in paths:raise ValueError('duplicate')
            paths[key]=p
    if set(paths)!=set(KEYS):raise ValueError('bands')
    if area is None:
        with rio.open(paths['B04']) as d:
            from shapely.geometry import box
            area=box(*transform_bounds(d.crs,'EPSG:4326',*d.bounds))
    dest.mkdir(parents=True)
    r,_=inspect(paths,area,dest/'Common.tif')
    r['id']='Local ASTER';save(dest,state,[r]);reports(dest,state,[r]);state.update(done=1,total=1)

def screen(q,rows,pool,dest,token,state):
    area=core.region(q['area']);crs,aff,inside=grid(area)
    dest.mkdir(parents=True,exist_ok=True)
    results=[];options=[];cache={}
    def check():
        import edition;edition.gate(state)
    def tick(n,t):
        check();state.update(mb=round(n/1048576,1),size=round(t/1048576,1))
    import recovery,edition
    plan=recovery.Recovery(q,rows,pool,area,crs,aff,inside,state)
    with tempfile.TemporaryDirectory() as tmp:
        for i,row in enumerate(plan):
            check();state.update(file='SWIR · '+row['date'],mb=0,size=0)
            paths={};maskfile=Path(tmp)/f'mask{i}.tif'
            try:
                bands,_=core.files(row['raw'],'a')
                if row['missing'] or 'SWIR' in row['flags']:raise ValueError('Unavailable requested bands or SWIR period')
                for k in KEYS:
                    path=Path(tmp)/f'{i}_{k}.tif';paths[k]=path
                    core.fetch(bands[k],path,token,tick);cache[bands[k]]=path
                r,mask=inspect(paths,area,maskfile,check)
                if r['status'] in ('pass','partial'):
                    # Verify all requested bands, not just SWIR, before accepting a scene.
                    for k in row['need']:
                        if k in KEYS:continue
                        check();path=edition.acquire(bands[k],token,tick);cache[bands[k]]=path
                        with rio.open(path) as d:
                            x=np.zeros(inside.shape,'float32')
                            for idx in d.indexes:
                                reproject(rio.band(d,idx),x,dst_crs=crs,dst_transform=aff,src_nodata=0,dst_nodata=np.nan)
                                mask &= np.isfinite(x)&(x!=0)
                    r['all_requested_valid']=round(100*int(mask.sum())/int(inside.sum()),4)
                    if mask.any():
                        r['status']='pass' if np.array_equal(mask,inside) else 'partial'
                        with rio.open(maskfile,'r+') as d:d.write(mask.astype('uint8'),1)
                        options.append((row,mask,maskfile,r));plan.accept(row,mask)
                    else:r['status']='unverified';r['warnings'].append('No common requested-band coverage')
            except InterruptedError:raise
            except Exception as ex:r=dict(status='unverified',warnings=[type(ex).__name__+': '+str(ex)[:120]])
            r.update(id=row['id'],date=row['date'],catalog_pct=row['cover'])
            results.append(r);save(dest,state,results);state['done']=i+1
        chosen=recovery.select(options,inside,plan.group)
        for i,o in enumerate(chosen,1):o[3]['selected']=i
        plan.finish(dest,chosen)
        save(dest,state,results);reports(dest,state,results)
        if not chosen:state.update(errors=1,issues=['No verified SWIR selection']);return
        for i,o in enumerate(chosen,1):core.shutil.copy(o[2],dest/f'valid_{i}.tif')
        core.run(q,[o[0] for o in chosen],dest,token,state,cache)


def reports(dest,state,results):
    import xlsxwriter
    def table(sheet,headers,rows,widths):
        ws=book.add_worksheet(sheet);ws.freeze_panes(1,1);ws.write_row(0,0,headers,header)
        for i,w in enumerate(widths):ws.set_column(i,i,w)
        for i,row in enumerate(rows,1):ws.write_row(i,0,row)
        ws.autofilter(0,0,len(rows),len(headers)-1)
    with xlsxwriter.Workbook(str(dest/'Quality.xlsx'),{'strings_to_formulas':False,'strings_to_urls':False}) as book:
        header=book.add_format({'bg_color':'#07554F','font_color':'white','bold':True})
        table('Scenes',['Scene','Status','Selected order','Footprint %','Common %','Unsaturated %','All requested valid %','Windows','Critical','Warnings'],[[r['id'],r['status'],r.get('selected'),r.get('catalog_pct'),r.get('common'),r.get('usable'),r.get('all_requested_valid'),r.get('windows'),', '.join(r.get('critical',[])),', '.join(r.get('warnings',[]))] for r in results],[53,16,18,17,16,18,18,12,40,40])
        with (dest/'Quality.csv').open(encoding='utf-8-sig') as f:
            data=list(csv.reader(f))
        def number(v):
            try:return float(v)
            except ValueError:return v
        table('Bands',data[0],[[number(x) for x in row] for row in data[1:]],[53,16]+[18]*10)
        table('Correlation',['Scene','Band']+KEYS,[[r['id'],k]+v for r in results for k,v in r.get('correlations',{}).items()],[53,12]+[14]*6)
    page=['<meta charset=utf-8><style>body{font:16px/1.7 Segoe UI,Arial;color:#153947;margin:4%}h1,h2{color:#00675d}table{width:100%;border-collapse:collapse}td,th{padding:6px;border-bottom:1px solid #ccd;text-align:center}th{background:#def2ee}section{break-inside:avoid}</style><h1>GeoSat 0.6.1 · ASTER SWIR</h1><p dir=rtl>التغطية المشتركة تشمل البكسلات غير الصفرية في الباندات الستة. عمود Unsaturated يستبعد أيضًا القيمة 255. لا يستبعد الفحص السحب المحلية. نسبة FFT مؤشر لتجمّع الطاقة حول النمط المختبر وليست نسبة تلف. استخدم الطباعة لحفظ PDF.</p><p>Screening only. Common excludes zero, Unsaturated also excludes 255. Local clouds unmasked. FFT is a frequency diagnostic, not damaged area.</p>']
    if 'combined' in state:page.append('<b>Selected union · '+str(state['combined'])+'%</b>')
    for r in results:
        page.append('<section><h2>'+html.escape(r['id'])+' · '+r['status']+'</h2><p>Common '+str(r.get('common','—'))+'% · Unsaturated '+str(r.get('usable','—'))+'% · '+html.escape(', '.join(r.get('critical',[])+r.get('warnings',[])))+'</p><table><tr><th>Band</th><th>Valid %</th><th>Levels</th><th>SD</th><th>FFT %</th><th>Neighbor r</th><th>Gradient r</th></tr>')
        for k,s in r.get('bands',{}).items():page.append('<tr><td>'+k+'</td>'+''.join('<td>'+str(s.get(t,'—'))+'</td>' for t in ['valid_pct','levels','sd','periodic_pct','neighbor_r','gradient_r'])+'</tr>')
        page.append('</table></section>')
    (dest/'Quality.html').write_text(''.join(page),encoding='utf8')
