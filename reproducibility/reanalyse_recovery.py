"""Descriptive reanalysis of archived GeoSat E01/E17 synthetic recovery comparison.
No application code is executed. Input is the original comparison and validation CSV.
"""
import argparse,csv,statistics
from collections import defaultdict
from decimal import Decimal as D
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('comparison',type=Path)
p.add_argument('validation',type=Path)
p.add_argument('output',type=Path)
a=p.parse_args()
rows=list(csv.DictReader(a.comparison.open()))
checks=list(csv.DictReader(a.validation.open()))
by={(int(r['seed']),int(r['budget']),r['method']):r for r in rows}
assert len(rows)==len(by)==216 and len(checks)==72
assert len({(r['seed'],r['budget']) for r in checks})==72
for r in checks:
    s,b=int(r['seed']),int(r['budget'])
    assert r['gap_match']=='True' and D(r['error'])==0
    assert abs(D(by[s,b,'GeoSat']['final_pct'])-D(r['reference']))<D('0.0000001')
for r in rows: assert int(r['additional'])==int(r['budget'])
out=[]
for budget in (1,3,5,10):
    for baseline in ('footprint','quality'):
        for stratum in ('all','0.1','0.3','0.6'):
            seeds=[s for s in range(18) if stratum=='all' or by[s,budget,'GeoSat']['cloud_probability']==stratum]
            vals=[(D(by[s,budget,'GeoSat']['final_pct'])-D(by[s,budget,baseline]['final_pct'])).quantize(D('.01')) for s in seeds]
            assert len(vals)==(18 if stratum=='all' else 6)
            out.append(dict(budget=budget,baseline=baseline,invalidity_probability=stratum,n=len(vals),
                mean_delta_pp=str(statistics.mean(vals)),median_delta_pp=str(statistics.median(vals)),
                min_delta_pp=str(min(vals)),max_delta_pp=str(max(vals)),wins=sum(v>0 for v in vals),
                ties=sum(v==0 for v in vals),losses=sum(v<0 for v in vals)))
with a.output.open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(out[0]));w.writeheader();w.writerows(out)
print('216 comparisons, 72 validation rows, exact matched budgets, 32 descriptive rows')
