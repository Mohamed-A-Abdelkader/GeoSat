"""Independently reconstruct archived synthetic fixtures and compare every saved gap cell.
Reproduces the fixed random fixture generator in run_v3_original.py, not GeoSat selection.
"""
import argparse,csv,json
from pathlib import Path
import numpy as np
from PIL import Image
p=argparse.ArgumentParser()
p.add_argument('masks',type=Path)
p.add_argument('output',type=Path)
a=p.parse_args()
rows=[]
xx=np.indices((100,100))[1]
for seed in range(18):
    rng=np.random.default_rng(seed); mm={}
    for i in range(13):
        x0=0 if i==0 else int(rng.integers(0,75))
        x1=35 if i==0 else min(100,x0+int(rng.integers(20,66)))
        footprint=(xx>=x0)&(xx<x1)
        mm[str(i)]=footprint & (rng.random(footprint.shape)>=[.1,.3,.6][seed%3])
        rng.integers(20,100)   # consume original random score, including the initial scene
    for b in (1,3,5,10):
        f=a.masks/f'{seed}_{b}'
        r=json.loads((f/'Recovery.json').read_text())
        ref=~np.logical_or.reduce([mm[k] for k in r['selected']])
        with Image.open(f/'RemainingGaps.tif') as ds:
            actual=np.array(ds)
            assert actual.shape==ref.shape and np.isin(actual,[0,1]).all()
        n=int(np.count_nonzero(actual!=ref))
        rows.append(dict(seed=seed,budget=b,selected=';'.join(r['selected']),cells=actual.size,gaps=int(ref.sum()),
                         reference_coverage_pct=100*(1-ref.mean()),mismatch_cells=n))
with a.output.open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
assert len(rows)==72 and sum(r['mismatch_cells'] for r in rows)==0, 'A mask differs from independent reconstruction'
print(f"{len(rows)} masks, {sum(r['cells'] for r in rows):,} cell comparisons, zero mismatches")
