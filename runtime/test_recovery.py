"""Offline synthetic regression checks for coverage recovery and retries."""
from pathlib import Path
from unittest.mock import patch
import tempfile
import numpy as np
import rasterio as rio
from shapely.geometry import box,mapping
from rasterio.transform import from_origin
import recovery,edition,core,quality

def row(id,foot,score=50,platform='landsat-8'):
    return dict(id=id,foot=mapping(foot),score=score,cover=100,date='2001-04-06',missing=[],need=['red'],flags=[],raw={'properties':{'platform':platform}})

def test_plan():
    area=box(0,0,10,10);inside=np.ones((10,10),bool);aff=from_origin(0,10,1,1);state={}
    a=row('initial',box(0,0,2,10));overlap=row('overlap',box(0,0,2,10),100);b=row('gap',box(2,0,10,10),10)
    plan=recovery.Recovery({'sensor':'s2','mode':'geo','replace':True,'alternatives':5},[a],[a,overlap,b],area,'EPSG:4326',aff,inside,state)
    masks={'initial':np.indices(inside.shape)[1]<2,'gap':np.indices(inside.shape)[1]>=2,'overlap':np.indices(inside.shape)[1]<2}
    options=[]
    for r in plan:
        mask=masks[r['id']];plan.accept(r,mask);options.append((r,mask,{}))
    assert [x[0]['id'] for x in options]==['initial','gap']
    chosen=recovery.select(options,inside,plan.group)
    with tempfile.TemporaryDirectory() as tmp:
        assert plan.finish(Path(tmp),chosen)==100
        with rio.open(Path(tmp)/'RemainingGaps.tif') as ds:assert not ds.read(1).any()
    assert state['recovery']['reason']=='complete' and state['recovery']['extra']==1
    # No compatible additional scene: report honest partial, not a fake success.
    state={};plan=recovery.Recovery({'sensor':'l','mode':'geo','replace':True,'alternatives':1},[a],[a,dict(b,raw={'properties':{'platform':'landsat-9'}})],area,'EPSG:4326',aff,inside,state)
    opts=[]
    for r in plan:plan.accept(r,masks[r['id']]);opts.append((r,masks[r['id']],{}))
    with tempfile.TemporaryDirectory() as tmp:assert plan.finish(Path(tmp),recovery.select(opts,inside,plan.group))==80
    assert state['recovery']['reason']=='candidate_limit'
    # Expanded catalog is used without changing dates or cloud filter.
    state={};q={'sensor':'s2','mode':'geo','replace':True,'alternatives':1,'limit':100,'start':'2000-01-01','end':'2002-01-01','cloud':10}
    plan=recovery.Recovery(q,[a],[a],area,'EPSG:4326',aff,inside,state)
    with patch.object(core,'search',return_value=([a,b],2)) as search:
        for r in plan:plan.accept(r,masks[r['id']])
        assert search.call_args.args[0]==dict(q,limit=core.CATALOG_MAX)
    assert state['recovery']['expanded'] and state['recovery']['coverage']==100

def test_screening():
    # Test basic automatic replacement with real synthetic GeoTIFF files and a failed primary scene.
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp);area=box(0,0,0.0027,0.0027);q={'sensor':'s2','mode':'geo','area':mapping(area),'replace':True,'strict':False,'alternatives':5,'merge':True}
        crs,aff,inside=quality.grid(area); h,w=inside.shape
        left=inside & (np.indices(inside.shape)[1]<w//2);right=inside&~left
        assets={}
        for name,mask in [('left',left),('right',right)]:
            path=p/(name+'.tif');assets[name]=path
            with rio.open(path,'w',driver='GTiff',height=h,width=w,count=1,dtype='uint16',crs=crs,transform=aff,nodata=0) as d:d.write(mask.astype('uint16')*100,1)
        a=row('left',box(0,0,.00135,.0027));bad=row('bad',area,100);b=row('right',box(.00135,0,.0027,.0027));state={}
        for r in (a,b,bad):r['raw']={'id':r['id']}
        def files(raw,k):return {'red':raw['id']},{}
        def pull(bands,names,token,state):
            if bands['red']=='bad':raise IOError('unavailable')
            return {'red':assets[bands['red']]}
        with patch.object(core,'files',side_effect=files),patch.object(edition,'pull',side_effect=pull),patch.object(core,'run') as run:
            edition.screening(q,[bad,a],[bad,a,b],p/'out','',state)
        assert state['combined']==100 and set(state['recovery']['selected'])=={'left','right'}
        assert run.called and (p/'out'/'Recovery.json').is_file()

def test_retry():
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp);count=[]
        def network(url,dest,token,tick):
            count.append(1)
            if len(count)<3:raise IOError('temporary')
            dest.write_bytes(b'valid metadata')
        with patch.object(edition,'home',p),patch.object(core,'network',side_effect=network),patch.object(edition.time,'sleep'):
            result=edition.acquire('https://example.invalid/metadata.xml','',lambda *_:None)
            assert result.read_bytes()==b'valid metadata' and len(count)==3
            edition.acquire('https://example.invalid/metadata.xml','',lambda *_:None)
            assert len(count)==3

if __name__=='__main__':
    for test in (test_plan,test_screening,test_retry):test();print(test.__name__,'PASS')
