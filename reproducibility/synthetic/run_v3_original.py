import argparse,csv,json,sys,time,hashlib,shutil,tempfile,os
from pathlib import Path
import numpy as np
from shapely.geometry import box,mapping
from rasterio.transform import from_origin
import rasterio
from unittest.mock import patch
from datetime import datetime
p=argparse.ArgumentParser();p.add_argument('--root',required=True);a=p.parse_args();root=Path(a.root).resolve();runtime=root/'runtime'
if not (runtime/'recovery.py').is_file(): raise SystemExit('Invalid GeoSat root')
out=Path(__file__).resolve().parent/('results_v3_'+datetime.now().strftime('%Y%m%d_%H%M%S'));out.mkdir()
def hashes(): return {str(f.relative_to(runtime)):hashlib.sha256(f.read_bytes()).hexdigest() for f in runtime.glob('*.py')}
before=hashes(); records=[]; checks=[]
with tempfile.TemporaryDirectory() as tmp:
    work=Path(tmp)/'runtime';work.mkdir()
    for f in runtime.glob('*.py'): shutil.copy2(f,work/f.name)
    sys.path.insert(0,str(work));import recovery,core,edition
    n=100; yy,xx=np.indices((n,n));inside=np.ones((n,n),bool);aff=from_origin(0,1,.01,.01);area=box(0,0,1,1)
    for seed in range(18):
        rng=np.random.default_rng(seed); masks={};rows=[]; feet={}
        for i in range(13):
            x0=0 if i==0 else int(rng.integers(0,75)); x1=35 if i==0 else min(100,x0+int(rng.integers(20,66)))
            f=(xx>=x0)&(xx<x1); cloud=[.1,.3,.6][seed%3];m=f&(rng.random(f.shape)>=cloud); key=str(i);masks[key]=m;feet[key]=f
            rows.append(dict(id=key,foot=mapping(box(x0/100,0,x1/100,1)),score=int(rng.integers(20,100)),date='2020-01-01',missing=[],need=['red'],flags=[],raw={'properties':{}}))
        for budget in (1,3,5,10):
            for method in ('GeoSat','quality','footprint'):
                start=time.perf_counter(); state={}; opts=[];union=masks['0'].copy(); ids=['0']; q=dict(sensor='s2',mode='geo',replace=True,alternatives=budget,limit=core.CATALOG_MAX)
                if method=='GeoSat':
                    plan=recovery.Recovery(q,[rows[0]],rows,area,'EPSG:4326',aff,inside,state)
                    for r in plan:
                        m=masks[r['id']];plan.accept(r,m);opts.append((r,m,{}))
                    ids=[r['id'] for r,m,_ in opts];chosen=recovery.select(opts,inside,plan.group)
                    dest=out/'masks'/f'{seed}_{budget}';dest.mkdir(parents=True)
                    reported=plan.finish(dest,chosen); selected=[r['id'] for r,m,_ in chosen]
                    ref=np.logical_or.reduce([masks[k] for k in selected]); expected=100*int(ref.sum())/inside.size
                    with rasterio.open(dest/'RemainingGaps.tif') as ds: gap=ds.read(1)
                    checks.append(dict(seed=seed,budget=budget,reported=reported,reference=expected,error=abs(reported-expected),gap_match=bool(np.array_equal(gap,~ref))))
                    union=np.logical_or.reduce([masks[k] for k in ids])
                else:
                    remaining=rows[1:].copy(); geometric=feet['0'].copy()
                    for _ in range(budget):
                        if union.all():break
                        r=max(remaining,key=lambda r:(r['score'],r['date']) if method=='quality' else (int((feet[r['id']]&~geometric).sum()),r['score'],r['date']));remaining.remove(r);ids.append(r['id']);union|=masks[r['id']];geometric|=feet[r['id']]
                records.append(dict(seed=seed,cloud_probability=cloud,budget=budget,method=method,initial_pct=100*masks['0'].mean(),final_pct=100*union.mean(),additional=len(ids)-1,ids=';'.join(ids),elapsed_s=time.perf_counter()-start))
for name,data in [('recovery_comparison.csv',records),('coverage_validation.csv',checks)]:
    with (out/name).open('w',newline='',encoding='utf-8') as f:w=csv.DictWriter(f,fieldnames=list(data[0]));w.writeheader();w.writerows(data)
(out/'summary.json').write_text(json.dumps(dict(synthetic_only=True,python=sys.version,numpy=np.__version__,rasterio=rasterio.__version__,cases=len(checks),comparisons=len(records),max_error=max(x['error'] for x in checks),all_gap_masks_match=all(x['gap_match'] for x in checks),source_python_unchanged=before==hashes(),source_hashes=before),indent=2),encoding='utf-8')
print('Results:',out)
