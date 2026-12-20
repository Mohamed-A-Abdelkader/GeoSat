"""Negative and compatibility fixtures for the 1.0.13 scoped release."""
import ast, io, json, os, zipfile
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pytest
import rasterio as rio
from rasterio.transform import from_origin
from shapely.geometry import box, mapping
import core, hyperion, hyperspectral, safety113

def tif(path,value,transform=None):
    with rio.open(path,'w',driver='GTiff',width=4,height=4,count=1,dtype='uint8',crs='EPSG:4326',transform=transform or from_origin(0,4,1,1)) as ds:
        ds.write(np.full((4,4),value,dtype='uint8'),1)

@pytest.mark.parametrize('present',[(),(1,),(2,),(3,),(1,3),(1,2,3)])
def test_mosaic_mask_association(tmp_path,present):
    out=tmp_path/'Mosaic';out.mkdir()
    paths=[]
    for i in range(1,4):
        f=tmp_path/f'{i}.tif';tif(f,i);paths.append(f)
        if i in present:tif(tmp_path/f'valid_{i}.tif',0)
    core.mosaic(paths,box(0,0,4,4),out,'B01',lambda:None)
    expected=next((i for i in range(1,4) if i not in present),0)
    with rio.open(out/'B01.tif') as ds:assert (ds.read(1)==expected).all()
    with rio.open(out/'B01_source.tif') as ds:assert (ds.read(1)==expected).all()

def test_merge_only_keeps_full_scene_and_ignores_optional_masks(tmp_path):
    a=tmp_path/'a.tif';b=tmp_path/'b.tif'
    tif(a,1);tif(b,2,from_origin(4,4,1,1));tif(tmp_path/'valid_1.tif',0)
    out=tmp_path/'Mosaic';out.mkdir()
    core.mosaic([a,b],box(1,1,2,2),out,'B01',lambda:None,full=True)
    with rio.open(out/'B01.tif') as ds:
        assert ds.width==8 and ds.height==4
        assert np.all(ds.read(1)[:,:4]==1) and np.all(ds.read(1)[:,4:]==2)

def test_mosaic_cancel_leaves_previous_output_intact(tmp_path):
    a=tmp_path/'a.tif';tif(a,1);out=tmp_path/'Mosaic';out.mkdir()
    prior=out/'B01.tif';tif(prior,99);digest=safety113.file_hash(prior)
    with pytest.raises(InterruptedError):core.mosaic([a],box(0,0,4,4),out,'B01',lambda:(_ for _ in ()).throw(InterruptedError()))
    assert safety113.file_hash(prior)==digest
    assert not (out/'B01_source.tif').exists() and not list(out.glob('.mosaic-*'))

def test_full_raster_verification(tmp_path):
    a=tmp_path/'a.tif';tif(a,1)
    assert safety113.raster_validate(a)['all_blocks_read']
    (tmp_path/'bad.tif').write_bytes(b'II*\x00junk')
    with pytest.raises(Exception):safety113.raster_validate(tmp_path/'bad.tif')

def test_disk_space_and_atomic_write(tmp_path,monkeypatch):
    f=tmp_path/'vault.bin';safety113.atomic_bytes(f,b'old')
    def fail(*a):raise OSError('replace failed')
    monkeypatch.setattr(safety113.os,'replace',fail)
    with pytest.raises(OSError):safety113.atomic_bytes(f,b'new')
    assert f.read_bytes()==b'old'
    monkeypatch.setattr(safety113.shutil,'disk_usage',lambda _:type('Disk',(),{'free':1})())
    with pytest.raises(OSError,match='Insufficient free disk space'):safety113.require_space(tmp_path,1024)

class Response:
    def __init__(self,data,status=200,headers=None,url='https://dds.cr.usgs.gov/fake/product.zip'):
        self.data=data;self.status_code=status;self.headers=dict(headers or {});self.url=url
    def raise_for_status(self):pass
    def __enter__(self):return self
    def __exit__(self,*args):return False
    def iter_content(self,*a,**k):yield self.data

def zip_bytes():
    s=io.BytesIO()
    with zipfile.ZipFile(s,'w') as z:z.writestr('README.txt','fixture')
    return s.getvalue()

def item():return {'url':'https://dds.cr.usgs.gov/fake/product.zip','fileName':'product.zip','entityId':'fixture','productId':'p'}

def test_hyperion_legacy_partial_restarts(tmp_path,monkeypatch):
    data=zip_bytes();(tmp_path/'product.zip.part').write_bytes(data[:10]);seen=[]
    def get(url,headers,**k):seen.append(headers);return Response(data,headers={'Content-Length':str(len(data))})
    monkeypatch.setattr(hyperion.requests,'get',get)
    r=hyperion._stream_download(item(),tmp_path,lambda:False,lambda p:None,retries=1)
    assert 'Range' not in seen[0] and (tmp_path/'product.zip').read_bytes()==data and r['status']=='downloaded_and_verified'
    # Verified completed archive can be reused without a second request.
    assert hyperion._stream_download(item(),tmp_path,lambda:False,lambda p:None,retries=1)['status']=='already_downloaded_and_verified'
    assert len(seen)==1

@pytest.mark.parametrize('headers',[{}, {'Content-Range':'bytes 9-49/50','ETag':'"v1"'}, {'Content-Range':'bytes 10-49/50','ETag':'"v2"'}, {'Content-Range':'bytes 10-40/50','ETag':'"v1"'}])
def test_hyperion_invalid_resume_rejected(tmp_path,monkeypatch,headers):
    (tmp_path/'product.zip.part').write_bytes(b'a'*10)
    safety113.atomic_json(tmp_path/'product.zip.part.json',{'identity':'fixture:p','etag':'"v1"','catalogSize':0,'total':50})
    seen=[]
    def get(url,headers,**k):seen.append(headers);return Response(b'x'*40,206,globals_headers)
    globals_headers=headers
    monkeypatch.setattr(hyperion.requests,'get',get)
    with pytest.raises(RuntimeError,match='Range'):hyperion._stream_download(item(),tmp_path,lambda:False,lambda p:None,retries=1)
    assert seen[0]['If-Range']=='"v1"' and not (tmp_path/'product.zip').exists()

def test_wrong_size_legacy_file_not_reused(tmp_path,monkeypatch):
    data=zip_bytes();(tmp_path/'product.zip').write_bytes(data)
    calls=[]
    def get(*a,**k):calls.append(1);return Response(data,headers={'Content-Length':str(len(data))})
    monkeypatch.setattr(hyperion.requests,'get',get)
    r=hyperion._stream_download(dict(item(),expectedSizeBytes=999),tmp_path,lambda:False,lambda p:None,retries=1)
    assert r['status']=='downloaded_and_verified' and calls

def test_hyperion_redirect_rejected_before_second_request(tmp_path,monkeypatch):
    calls=[]
    def get(*a,**k):calls.append(1);return Response(b'',302,{'Location':'http://unapproved.example.invalid/file'})
    monkeypatch.setattr(hyperion.requests,'get',get)
    with pytest.raises(RuntimeError):hyperion._stream_download(item(),tmp_path,lambda:False,lambda p:None,retries=1)
    assert len(calls)==1

def test_archive_path_and_duplicate_protection(tmp_path):
    z=tmp_path/'a.zip'
    with zipfile.ZipFile(z,'w') as f:
        f.writestr('../outside.tif',b'wrong')
        f.writestr('CON.tif',b'wrong')
        f.writestr('safe.tif',b'first')
        f.writestr('SAFE.TIF',b'second')
    dest=tmp_path/'out'
    with pytest.raises(ValueError,match='Duplicate'):hyperion._extract_product_archive(z,dest)
    assert not (tmp_path/'outside.tif').exists() and not (dest/'CON.tif').exists()
    assert (dest/'safe.tif').read_bytes()==b'first'

def test_fake_netcdf_and_real_variable(tmp_path):
    fake=tmp_path/'bad.nc';fake.write_bytes(hyperspectral.HDF5_SIGNATURE+b'x'*1024)
    with pytest.raises(ValueError):hyperspectral._validate_netcdf4(fake)
    # scipy is an existing test/runtime dependency; fixture is actual classic NetCDF.
    from scipy.io import netcdf_file
    path=tmp_path/'good.nc.part'
    with netcdf_file(path,'w') as f:
        for n,size in [('bands',3),('y',30),('x',30)]:f.createDimension(n,size)
        f.createVariable('reflectance','f',('bands','y','x'))[:]=np.ones((3,30,30),dtype='float32')
    assert hyperspectral._netcdf_science(path,'RFL')['bands']==3
    with pytest.raises(ValueError):hyperspectral._netcdf_science(path,'MASK')

def test_cmr_short_pages(monkeypatch):
    def get(_url,**p):
        start=(p['page_num']-1)*20
        return {'feed':{'entry':[{'id':str(i)} for i in range(start,min(start+20,250))]}}
    monkeypatch.setattr(core,'getjson',get)
    assert len(core.cmr_pages('https://example.invalid',{},150))==150

def test_stac_short_pages(monkeypatch):
    class R:
        def __init__(self,start):self.start=start
        def raise_for_status(self):pass
        def json(self):return {'features':[{'id':str(i)} for i in range(self.start,min(self.start+20,250))],'links':[{'rel':'next','href':'https://example.invalid/search?page='+str(self.start+20)}]}
    monkeypatch.setattr(core.requests,'get',lambda url,**kw:R(int(url.split('page=')[-1]) if 'page=' in url else 0))
    assert len(core.stac_pages('https://example.invalid',{},150))==150

def test_all_levels_isolated_and_failure_does_not_discard_success(monkeypatch,tmp_path):
    opts=[{'id':'VERIFY-'+level,'processingLevel':level} for level in ('ALL','L1T','L1GST','L1R')]
    row={'id':'S','selectedProductId':'VERIFY-ALL','options':opts}
    calls=[]
    def worker(req,rows,dest,cb,stop,label,opts):
        level=rows[0]['selectedProductId'];calls.append(level)
        if level=='VERIFY-L1R':raise ValueError('not verified')
        return {'status':'complete','files':[{'filename':level,'sha256':'x'}],'band_files':[level],
                'completed_files':1,'total_files':1,'downloaded_bytes':10,'expectedCalibratedBandCount':198,'downloadedCalibratedBandCount':198}
    monkeypatch.setattr(hyperion,'_download_worker_single',worker)
    result=hyperion.download_worker(None,[row],tmp_path,lambda p:None,lambda:False,'job')
    assert calls==['VERIFY-L1T','VERIFY-L1GST','VERIFY-L1R']
    assert result['status']=='partial' and result['completed_files']==2 and len(result['levelOutcomes'])==3
    assert result['downloadedCalibratedBandCount']==396

def test_server_activity_states():
    tree=ast.parse(Path(__file__).with_name('app.py').read_text())
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='application_active')
    states=dict(active_api_requests=0,state={},hyperion_download_state={},emit_download_state={},hyperion_search_state={},hyperion_search_thread=None,offline_state={})
    exec(compile(ast.Module(body=[fn],type_ignores=[]),'app.py','exec'),states)
    active=states['application_active'];assert not active()
    for name,status in [('hyperion_download_state','downloading'),('emit_download_state','downloading'),('hyperion_search_state','searching'),('offline_state','queued')]:
        states[name]['status']=status;assert active();states[name].clear()
    states['active_api_requests']=1;assert active()
