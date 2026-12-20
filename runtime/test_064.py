from pathlib import Path
import tempfile
from unittest.mock import patch
import numpy as np,rasterio as rio
from shapely.geometry import box,mapping
from rasterio.transform import from_origin
import core,edition,multi,usgs,cdse

def test_landsat():
    q=dict(sensor='l',ls='8',product='l1')
    expected=[f'B{i}' for i in range(1,12)]
    assert set(core.wanted('l','all',expected[:-1],q))==set(expected)
    assert set(core.wanted('l','all',['qa_pixel'],dict(q,product='l2')))=={f'B{i}' for i in range(1,8)}|{'ST_B10'}
    assert 'ST_B10' not in core.wanted('l','all',[],dict(q,product='l2',_sr_only=True))
    assert 'qa_pixel' in core.wanted('l','all',['qa_pixel'],dict(q,aux=True))
    assert set(core.band_groups(dict(q,ls='7',_sid='LE07'),[])['tir'])=={'B6_VCID_1','B6_VCID_2'}
    raw={'assets':{'lwir':{'href':'https://landsatlook.usgs.gov/data/LE07_L2SP_ST_B6.TIF'},'red':{'href':'https://landsatlook.usgs.gov/data/LE07_L2SP_SR_B3.TIF'},'mtl':{'href':'https://landsatlook.usgs.gov/data/LE07_L2SP_MTL.txt'}}}
    bands,meta=core.files(raw,'l');assert set(bands)=={'ST_B6','B3'} and 'mtl' in meta
    assert multi.prefix('l','ST_B6','LE07')=='B6_'
    assert multi.prefix('l','B6_VCID_2','LE07')=='B6_'
    base={'area':mapping(box(30,25,31,26)),'start':'2024-01-01','end':'2024-02-01','cloud':10,'limit':50,'mode':'all','ls':'8','sensor':'l','product':'l1','provider':'usgs'}
    with patch.object(usgs,'search',return_value=[]) as m:core.search(base);assert m.called

def test_cdse():
    f={'Id':'a1234567-1234-1234-1234-123456789012','Name':'S2A_MSIL1C_TEST.SAFE'}
    def node(n):return {'Name':n,'ContentLength':100}
    def listing(path):
        if path.endswith('Nodes(GRANULE)'):return [node('TILE')]
        if path.endswith('Nodes(TILE)'):return [node('MTD_TL.xml'),node('IMG_DATA')]
        if path.endswith('Nodes(IMG_DATA)'):return [node('TILE_B'+b+'.jp2') for b in cdse.NAMES]
        return [node('MTD_MSIL1C.xml'),node('GRANULE')]
    with patch.object(cdse,'listnodes',side_effect=listing):assets=cdse.resolve(f,'l1c')
    b,m=core.files({'assets':assets,'cdse':f},'s2');assert len(b)==13 and len(m)==2
    assert set(core.wanted('s2','all',b,{'sensor':'s2','product':'l1c'}))==set(b)
    assert multi.filename({'sensor':'s2','prefix':True},{'id':'test'},'cirrus',b['cirrus']).endswith('_B10.tif')
    assert cdse.filename(b['cirrus'])=='TILE_B10.jp2'

def test_merge_and_disabled():
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);p1=d/'a.tif';p2=d/'b.tif';aoi=box(30.01,25.01,30.02,25.02)
        for p,x,v in [(p1,30,100),(p2,30.02,200)]:
            with rio.open(p,'w',driver='GTiff',width=2,height=3,count=1,dtype='uint16',crs='EPSG:4326',transform=from_origin(x,25.03,.01,.01),nodata=0) as out:out.write(np.full((1,3,2),v,dtype='uint16'))
        q=dict(sensor='s2',provider='pc',mode='groups',groups=['vnir'],area=mapping(aoi),merge=True,quality_level='disabled',prefix=True)
        rows=[dict(id='scene1',need=['red'],raw={'id':'one'}),dict(id='scene2',need=['red'],raw={'id':'two'})]
        dest=d/'out';state={}
        def fakefiles(raw,k):return {'red':str(p1 if raw['id']=='one' else p2)},{}
        def fakefetch(url,out,*_):__import__('shutil').copyfile(url,out)
        with patch.object(core,'files',side_effect=fakefiles),patch.object(core,'fetch',side_effect=fakefetch),patch.object(multi,'assess',side_effect=AssertionError('disabled QA must not run')):
            core.run(q,rows,dest,'',state)
        assert not state['errors'],state
        out=dest/'Mosaic'/'B4_red.tif'
        with rio.open(out) as ds:
            assert ds.width>=4 and ds.bounds.left<=30 and ds.bounds.right>=30.04-1e-7
            assert 100 in ds.read(1) and 200 in ds.read(1)
        assert not list((dest/'Scene_01').glob('*.tif')) and p1.exists() and p2.exists()
        assert (dest/'Scene_01'/'Metadata'/'catalog.json').exists()
        # On a failed merge the downloaded originals stay intact.
        with patch.object(core,'files',side_effect=fakefiles),patch.object(core,'fetch',side_effect=fakefetch),patch.object(core,'mosaic',side_effect=ValueError('test')):
            core.run(q,rows,d/'failed','',{})
        assert list((d/'failed'/'Scene_01').glob('*tif'))

if __name__=='__main__':
    for test in (test_landsat,test_cdse,test_merge_and_disabled):test();print(test.__name__,'PASS')
