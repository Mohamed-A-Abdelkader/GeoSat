"""Bounded adaptive scene recovery. Never widens scientific search filters."""
import numpy as np
import rasterio as rio
from rasterio.features import geometry_mask
from rasterio.warp import transform_geom
from affine import Affine
from shapely.geometry import mapping

class Recovery:
    def __init__(self,q,rows,pool,area,crs,aff,inside,state):
        self.q=q;self.state=state;self.pending=list(rows);self.pool={r['id']:r for r in pool};self.seen=set();self.initial={r['id'] for r in rows}
        self.inside=inside;self.unions={};self.limit=int(q.get('alternatives',10)) if q.get('replace') else 0;self.extra=0;self.expanded=False
        self.stride=max(1,int(np.ceil(max(inside.shape)/320)))
        self.aff=aff*Affine.scale(self.stride,self.stride);self.crs=crs;self.area=area
        self.state.update(recovery={'extra':0,'limit':self.limit,'expanded':False,'coverage':0,'reason':'checking'},total=len(rows)+self.limit,done=0)
    def group(self,row):
        if self.q['sensor']=='l':return row['raw']['properties'].get('platform',row['id'][:4])
        if self.q['sensor']=='s1':
            p=row['raw']['properties'];return (p.get('sat:orbit_state'),p.get('sat:relative_orbit'))
        return 'same'
    def remaining(self,row=None):
        group=self.group(row) if row else max(self.unions,key=lambda x: self.unions[x].sum(),default=None)
        union=self.unions.get(group)
        return self.inside if union is None else self.inside & ~union
    def coverage(self):
        return round(100*max((int(x.sum()) for x in self.unions.values()),default=0)/int(self.inside.sum()),4)
    def accept(self,row,mask):
        group=self.group(row)
        if group not in self.unions:self.unions[group]=np.zeros_like(self.inside)
        self.unions[group]|=mask & self.inside
        self.state['recovery'].update(coverage=self.coverage())
    def eligible(self,r):
        return r['id'] not in self.seen and not r['missing'] and bool(r['need']) and not (__import__('core').wants_swir(self.q) and 'SWIR' in r['flags'])
    def rank(self,r):
        rem=self.inside[::self.stride,::self.stride].copy()
        union=self.unions.get(self.group(r))
        if union is not None:rem&=~union[::self.stride,::self.stride]
        try:
            geom=transform_geom('EPSG:4326',self.crs,r['foot'])
            footprint=geometry_mask([geom],rem.shape,self.aff,invert=True,all_touched=True)
            gain=int((rem&footprint).sum())
        except Exception:gain=0
        return gain,r['score'],r['date']
    def __iter__(self):
        import core,edition
        while True:
            edition.gate(self.state)
            if self.pending:
                row=self.pending.pop(0)
                if row['id'] in self.seen:continue
            else:
                if any(np.array_equal(x,self.inside) for x in self.unions.values()):reason='complete';break
                if self.extra>=self.limit:reason='candidate_limit' if self.limit else 'recovery_disabled';break
                candidates=[r for r in self.pool.values() if self.eligible(r)]
                # Search the same catalog again with an expanded result limit once.
                if (not candidates or max(self.rank(r)[0] for r in candidates)==0) and not self.expanded and int(self.q.get('limit',50))<core.CATALOG_MAX:
                    self.expanded=True;self.state['recovery']['expanded']=True;self.state['file']='Searching additional scenes'
                    try:
                        found,_=core.search(dict(self.q,limit=core.CATALOG_MAX))
                        self.pool.update({r['id']:r for r in found})
                    except InterruptedError:raise
                    except Exception as ex:self.state['recovery']['search_error']=type(ex).__name__
                    candidates=[r for r in self.pool.values() if self.eligible(r)]
                if not candidates:reason='no_more_candidates';break
                row=max(candidates,key=self.rank);self.extra+=1
            self.seen.add(row['id']);self.state['recovery'].update(extra=self.extra,coverage=self.coverage(),candidate=row['id'])
            yield row
        self.state['recovery'].update(reason=reason,coverage=self.coverage())
    def finish(self,dest,selected):
        import core
        left=self.inside.copy()
        for row,mask,*_ in selected:left&=~mask
        pct=round(100*(1-int(left.sum())/int(self.inside.sum())),4)
        if left.any() and pct==100:pct=99.9999
        self.state['combined']=pct
        self.state['recovery'].update(coverage=pct,missing_pixels=int(left.sum()),selected=[x[0]['id'] for x in selected])
        if not left.any():self.state['recovery']['reason']='complete'
        with rio.open(dest/'RemainingGaps.tif','w',driver='GTiff',dtype='uint8',count=1,width=left.shape[1],height=left.shape[0],transform=self.aff*Affine.scale(1/self.stride,1/self.stride),crs=self.crs,nodata=255,compress='deflate') as ds:
            ds.write(np.where(self.inside,left.astype('uint8'),255).astype('uint8'),1)
        core.write(dest/'Recovery.json',self.state['recovery'])
        return pct

def select(options,inside,group):
    """Choose best compatible group, then greedy exact union; deterministic ties."""
    if not options:return []
    unions={}
    for o in options:
        g=group(o[0]);unions.setdefault(g,np.zeros_like(inside));unions[g]|=o[1]&inside
    bestgroup=max(unions,key=lambda g:int(unions[g].sum()))
    remaining=inside.copy();out=[];options=[x for x in options if group(x[0])==bestgroup]
    while options and remaining.any():
        best=max(options,key=lambda x:(int((remaining&x[1]).sum()),x[0]['score']))
        if not (remaining&best[1]).any():break
        remaining&=~best[1];out.append(best);options=[x for x in options if x is not best]
    return out
