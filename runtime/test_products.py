from unittest.mock import patch
from shapely.geometry import box,mapping
import core

def test_groups():
    q={'sensor':'a','product':'AST_L1T','groups':['vnir','swir']}
    b=['B01','B02','B03N']+[f'B{i:02d}' for i in range(4,15)]
    assert core.wanted('a','groups',b,q)==b[:9]
    q['groups']=['tir'];assert core.wanted('a','groups',b,q)==b[9:]
    q['product']='AST_09T';assert not core.wants_swir(dict(q,mode='all'))
    assert core.wanted('a','meta',b,q)==[]
    assert core.wanted('a','all',b[9:],q)==b[9:]
    q['product']='AST_L1T';assert core.wanted('a','all',b,q)==b
    assert core.wanted('a','all',b[:9],q)==b
    q={'sensor':'s2','product':'l2a','groups':['swir']}
    assert core.wanted('s2','groups',['swir16','swir22','scl'],q)==['swir16','swir22']
    assert core.wanted('s2','visual',['visual'],q)==['visual']

def test_routes():
    base={'area':mapping(box(30,25,31,26)),'start':'2004-01-01','end':'2005-01-01','cloud':100,'limit':999,'mode':'groups','groups':['vnir','swir'],'ls':'any'}
    q=dict(base,sensor='a',product='AST_07XT',provider='nasa')
    raw={'title':'test','time_start':'2004-01-01','cloud_cover':5,'polygons':[['25 30 25 31 26 31 26 30 25 30']], 'links':[{'href':f'https://{core.NASA}/lp-prod-protected/AST_07XT/example_{x}.tif'} for x in ['B01','B02','B03N','B04','B05','B06','B07','B08','B09']]}
    with patch.object(core,'cmr_pages',return_value=[raw]) as mock:
        rows,n=core.search(q);assert rows[0]['need']==['B01','B02','B03N','B04','B05','B06','B07','B08','B09'];assert not rows[0]['missing'];assert mock.call_args.args[1]['short_name']=='AST_07XT';assert mock.call_args.args[2]==999;assert q['cloud']==30
    raw['title']='nine only';q=dict(q,product='AST_L1T',mode='all')
    with patch.object(core,'cmr_pages',return_value=[raw]):
        rows,n=core.search(q);assert rows[0]['missing']==['B10','B11','B12','B13','B14'];assert not rows[0]['auto']
    raw['title']='full';raw['links'] += [{'href':f'https://{core.NASA}/lp-prod-protected/AST_L1T/example_TIR_B{i}.tif'} for i in range(10,15)]
    with patch.object(core,'cmr_pages',return_value=[raw]):
        rows,n=core.search(q);assert len(rows[0]['need'])==14;assert not rows[0]['missing'];assert rows[0]['auto']
    with patch.object(core,'stac_pages',return_value=[]) as mock:
        core.search(dict(base,sensor='s2',provider='aws',product='c1'));assert mock.call_args.args[1]['collections']=='sentinel-2-c1-l2a'
        core.search(dict(base,sensor='l',provider='pc',product='mss'));assert mock.call_args.args[1]['collections']=='landsat-c2-l1'
    assert 'e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com' in core.OPEN_HOSTS

if __name__=='__main__':
    test_groups();print('test_groups PASS');test_routes();print('test_routes PASS')
