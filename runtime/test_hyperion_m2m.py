import io, tempfile, zipfile, hashlib, unittest
import numpy as np
import rasterio as rio
from rasterio.io import MemoryFile
from pathlib import Path
from unittest.mock import patch
import hyperion

AREA={'type':'Polygon','coordinates':[[[30,20],[32,20],[32,22],[30,22],[30,20]]]}
SCENE={'entityId':'EO1H1230452006123ABC','displayId':'EO1H1230452006123ABC','acquisitionDate':'2006-05-03','cloudCover':None,
       'spatialBounds':{'upperLeft':{'longitude':30.2,'latitude':21.8},'upperRight':{'longitude':31.8,'latitude':21.8},
                        'lowerRight':{'longitude':31.8,'latitude':20.2},'lowerLeft':{'longitude':30.2,'latitude':20.2}}}
OPTIONS=[
 {'id':101,'entityId':SCENE['entityId'],'productName':'EO-1 Hyperion Level 1T Product Bundle','available':True,'bulkAvailable':True,'downloadSystem':'dds','filesize':1024},
 {'id':'prod-l1r','entityId':SCENE['entityId'],'productName':'EO-1 Hyperion Level 1R Product','available':True,'bulkAvailable':True,'downloadSystem':'dds'},
 {'id':'browse','entityId':SCENE['entityId'],'productName':'Full Resolution Browse','available':True,'bulkAvailable':True,'downloadSystem':'dds'},
]

def make_tif_bytes():
 with MemoryFile() as mem:
  with mem.open(driver='GTiff',height=8,width=8,count=1,dtype='int16',crs='EPSG:4326',
                transform=rio.transform.from_origin(30,22,0.01,0.01),nodata=-9999) as ds:
   ds.write(np.arange(64,dtype='int16').reshape(8,8)+1,1)
  return mem.read()

def make_hyperion_zip():
 buf=io.BytesIO()
 with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
  z.writestr('EO1H1230452006123ABC_B008_L1T.TIF',make_tif_bytes())
  z.writestr('EO1H1230452006123ABC_metadata.txt','test metadata')
 return buf.getvalue()

class MockM2M:
 def __init__(self, permissions=None): self.calls=[];self.permissions=permissions or ['user','download','order']
 def __call__(self, endpoint, payload=None):
  self.calls.append((endpoint,payload or {}))
  if endpoint=='dataset-search':
   return [{'datasetAlias':'eo1_hyperion','datasetName':'Earth Observing-1 Hyperion','collectionName':'EO-1 Hyperion'}]
  if endpoint=='permissions': return self.permissions
  if endpoint=='scene-search': return {'totalHits':1,'results':[SCENE]}
  if endpoint=='download-options': return OPTIONS
  if endpoint=='download-request':
   return {'availableDownloads':[{'downloadId':'dl-1','entityId':SCENE['entityId'],'productName':'EO-1 Hyperion Level 1T Product Bundle','url':'https://dds.cr.usgs.gov/fake/hyperion.zip'}],'preparingDownloads':[]}
  raise AssertionError(endpoint)

class Response:
 def __init__(self, body, url):
  self.body=body;self.url=url;self.status_code=200
  self.headers={'Content-Length':str(len(body)),'Content-Disposition':'attachment; filename="hyperion.zip"','Content-Type':'application/zip'}
 def __enter__(self): return self
 def __exit__(self,*a): return False
 def raise_for_status(self): pass
 def iter_content(self,n):
  for i in range(0,len(self.body),n): yield self.body[i:i+n]

class HyperionTests(unittest.TestCase):
 def test_dataset_discovery_and_search(self):
  api=MockM2M()
  result=hyperion.search_scenes(api,AREA,'2001-01-01','2020-01-01',25,'auto')
  self.assertEqual(result['dataset'],'eo1_hyperion')
  self.assertEqual(result['count'],1)
  self.assertEqual(len(result['rows']),1)
  row=result['rows'][0]
  self.assertEqual(row['entityId'],SCENE['entityId'])
  self.assertAlmostEqual(row['coverage'],64,delta=1)
  self.assertIsNotNone(row['foot'])
  self.assertTrue(row['downloadable'])
  self.assertTrue(row['suggested'])
  self.assertFalse(next(o for o in row['options'] if o['id']=='browse')['spectral'])
  self.assertNotIn('browse',[o['id'] for o in row['availableOptions']])
  self.assertEqual(row['availableOptions'][0]['id'],'101')
  self.assertEqual(row['date'],'2006-05-03')
  search_payload=next(p for e,p in api.calls if e=='scene-search')
  self.assertEqual(search_payload['acquisitionFilter'] if 'acquisitionFilter' in search_payload else search_payload['sceneFilter']['acquisitionFilter'],{'start':'2001-05-01','end':'2017-03-13'})


 def test_official_alias_fallback_when_inventory_omits_retired_dataset(self):
  calls=[]
  def api(endpoint,payload=None):
   calls.append((endpoint,payload or {}))
   if endpoint=='dataset-search': return [{'datasetAlias':'eo1_ali','datasetName':'EO-1 ALI'}]
   if endpoint=='permissions': return ['user','download']
   if endpoint=='scene-search':
    if payload.get('datasetName')=='EO1-HYPERION': return {'totalHits':1,'results':[SCENE]}
    raise ValueError('invalid dataset alias')
   if endpoint=='download-options': return OPTIONS
   raise AssertionError(endpoint)
  result=hyperion.search_scenes(api,AREA,'2001-05-01','2017-03-13')
  self.assertTrue(result['datasetAliasFallback'])
  self.assertEqual(result['dataset'],'EO1-HYPERION')
  self.assertEqual(result['rows'][0]['id'],SCENE['entityId'])


 def test_footprint_parser_accepts_json_string_and_bbox(self):
  geom=hyperion._footprint_from_bounds('{"type":"Polygon","coordinates":[[[30,20],[31,20],[31,21],[30,21],[30,20]]]}')
  self.assertIsNotNone(geom)
  bbox=hyperion._footprint_from_bounds([30,20,31,21])
  self.assertIsNotNone(bbox)

 def test_actual_m2m_aliases_prioritize_hyperion_and_reject_ali(self):
  calls=[]
  def api(endpoint,payload=None):
   calls.append((endpoint,payload or {}))
   if endpoint=='dataset-search':
    return [
     {'datasetAlias':'eo1_ali_cloud_band_files_combined','datasetName':'EO-1 ALI'},
     {'datasetAlias':'eo1_ali_pub','datasetName':'EO-1 ALI'},
     {'datasetAlias':'eo1_hyp_cloud_band_files_combined','datasetName':'EO-1 Hyperion Cloud Band Files'},
     {'datasetAlias':'eo1_hyp_pub','datasetName':'EO-1 Hyperion'},
    ]
   if endpoint=='scene-search':
    alias=payload.get('datasetName')
    if alias=='eo1_hyp_pub':
     return {'totalHits':2,'results':[dict(SCENE),dict(SCENE,entityId='EO1A0250282017071110K2',displayId='EO1A0250282017071110K2')]}
    raise AssertionError('Public Hyperion alias should be selected first')
   if endpoint=='permissions': return ['download']
   if endpoint=='download-options': return OPTIONS
   raise AssertionError(endpoint)
  result=hyperion.search_scenes(api,AREA,'2001-05-01','2017-03-13')
  self.assertEqual(result['dataset'],'eo1_hyp_pub')
  self.assertEqual(result['datasetMatches'],2)
  self.assertEqual(result['count'],1)
  self.assertTrue(result['rows'][0]['id'].startswith('EO1H'))
  self.assertEqual(result['rejectedNonHyperionScenes'],1)
  self.assertNotIn('eo1_ali_pub',result['datasetAliases'])
  options_calls=[payload for endpoint,payload in calls if endpoint=='download-options']
  self.assertTrue(options_calls and options_calls[0].get('includeSecondaryFileGroups') is True)

 def test_processing_level_preference_uses_only_live_matching_options(self):
  api=MockM2M()
  result=hyperion.search_scenes(api,AREA,'2001-05-01','2017-03-13',25,'l1r')
  row=result['rows'][0]
  self.assertEqual([o['id'] for o in row['availableOptions']],['prod-l1r'])
  self.assertTrue(row['suggested'])

 def test_no_download_permission_still_searches(self):
  api=MockM2M(['user'])
  result=hyperion.search_scenes(api,AREA,'2001-05-01','2017-03-13')
  self.assertFalse(result['downloadPermission'])
  self.assertEqual(result['rows'][0]['options'],[])
  self.assertIn('permission',result['optionsError'].lower())
  self.assertFalse(any(e=='download-options' for e,_ in api.calls))

 def test_no_dataset_alias_is_explicit(self):
  def api(endpoint,payload=None):
   if endpoint=='dataset-search': return [{'datasetAlias':'eo1_ali','datasetName':'EO-1 ALI'}]
   if endpoint=='permissions': return ['user','download']
   if endpoint=='scene-search': raise ValueError('invalid dataset alias')
   return []
  with self.assertRaisesRegex(ValueError,'no valid EO-1 Hyperion dataset alias'):
   hyperion.search_scenes(api,AREA,'2001-05-01','2017-03-13')

 def test_download_request_stream_zip_and_sha256(self):
  payload=make_hyperion_zip()
  api=MockM2M()
  scene={'entityId':SCENE['entityId'],'selectedProductId':'101','options':hyperion._normalize_options(OPTIONS)}
  state=[]
  with tempfile.TemporaryDirectory() as d, patch.object(hyperion.requests,'get',return_value=Response(payload,'https://dds.cr.usgs.gov/fake/hyperion.zip')):
   result=hyperion.download_worker(api,[scene],d,lambda p:state.append(p),lambda:False,'test-label',{'bandNumberPrefix':True,'spectralTypePrefix':True,'qualityScreening':True,'qualityLevel':'standard','qualityFilenameStatus':True,'qualityReport':True})
   target=Path(result['files'][0]['path'])
   self.assertTrue(target.exists())
   self.assertEqual(target.name,'hyperion.zip')
   self.assertEqual(result['files'][0]['sha256'],hashlib.sha256(payload).hexdigest())
   self.assertEqual(result['files'][0]['status'],'downloaded_and_verified')
   self.assertEqual(result['band_file_count'],1)
   self.assertTrue(Path(result['band_files'][0]).name.startswith('B008_VNIR_VALID_'))
   self.assertTrue(result['quality_report'])
   self.assertTrue(Path(result['quality_report']).is_file())
   self.assertEqual(result['quality_records'][0]['quality_status'],'VALID')
   request_payload=next(p for e,p in api.calls if e=='download-request')
   self.assertEqual(request_payload['downloads'][0]['productId'],101)
   self.assertIsInstance(request_payload['downloads'][0]['productId'],int)




 def test_band_cloud_option_expands_to_every_available_secondary_band(self):
  parent={
   'id':'parent-band-group','apiId':'parent-band-group','entityId':SCENE['entityId'],
   'productName':'EO-1 Hyperion L1T BAND CLOUD DOWNLOADS','available':True,
   'directAvailable':False,'bulkAvailable':False,'spectral':True,
   'secondaryDownloads':[
    {'id':'band-008','entityId':SCENE['entityId'],'productName':'EO-1 Hyperion L1T Band 008',
     'bandNumber':8,'bulkAvailable':True},
    {'id':'band-009','entityId':SCENE['entityId'],'productName':'EO-1 Hyperion L1T Band 009',
     'bandNumber':9,'bulkAvailable':True},
    {'id':'band-010','entityId':SCENE['entityId'],'productName':'EO-1 Hyperion L1T Band 010',
     'bandNumber':10,'bulkAvailable':False,'available':False},
   ]
  }
  scene=dict(SCENE,options=[parent],selectedProductId='parent-band-group')
  request_payloads=[]
  def api(endpoint,payload=None):
   payload=payload or {}
   if endpoint=='download-request':
    request_payloads.append(payload)
    return {'availableDownloads':[
     {'entityId':SCENE['entityId'],'productId':'band-008','url':'https://dds.cr.usgs.gov/band008','fileName':'EO1H1230452006123ABC_B008_L1T.TIF'},
     {'entityId':SCENE['entityId'],'productId':'band-009','url':'https://dds.cr.usgs.gov/band009','fileName':'EO1H1230452006123ABC_B009_L1T.TIF'},
    ]}
   raise AssertionError(endpoint)
  class TiffResponse(Response):
   def __init__(self,body,url,filename):
    self.body=body;self.url=url;self.status_code=200
    self.headers={'Content-Length':str(len(body)),'Content-Disposition':f'attachment; filename="{filename}"','Content-Type':'image/tiff'}
  payload=make_tif_bytes()
  with tempfile.TemporaryDirectory() as d, patch('hyperion.requests.get',side_effect=[
   TiffResponse(payload,'https://dds.cr.usgs.gov/band008','EO1H1230452006123ABC_B008_L1T.TIF'),
   TiffResponse(payload,'https://dds.cr.usgs.gov/band009','EO1H1230452006123ABC_B009_L1T.TIF'),
  ]):
   result=hyperion.download_worker(api,[scene],d,lambda p:None,lambda:False,'band-label',{})
   requested_ids=[str(x['productId']) for x in request_payloads[0]['downloads']]
   self.assertEqual(requested_ids,['band-008','band-009'])
   self.assertEqual(result['completed_files'],2)
   self.assertEqual(result['band_file_count'],2)
   self.assertTrue(any('only 2 of 3' in warning for warning in result['processing_warnings']))
   names=[Path(x).name for x in result['band_files']]
   self.assertTrue(any(x.startswith('B008_VNIR_') for x in names))
   self.assertTrue(any(x.startswith('B009_VNIR_') for x in names))

 def test_download_retrieve_waits_for_usgs_preparation(self):
  payload=make_hyperion_zip();calls=[]
  def api(endpoint,data=None):
   calls.append((endpoint,data or {}))
   if endpoint=='download-request': return {'availableDownloads':[],'preparingDownloads':[{'downloadId':'wait-1','entityId':SCENE['entityId']}],'duplicateProducts':{}}
   if endpoint=='download-retrieve': return {'available':[{'downloadId':'wait-1','entityId':SCENE['entityId'],'productName':'EO-1 Hyperion Level 1T Product Bundle','url':'https://dds.cr.usgs.gov/fake/hyperion.zip'}],'requested':[]}
   raise AssertionError(endpoint)
  scene={'entityId':SCENE['entityId'],'selectedProductId':'101','options':hyperion._normalize_options(OPTIONS)}
  with tempfile.TemporaryDirectory() as d, patch.object(hyperion.requests,'get',return_value=Response(payload,'https://dds.cr.usgs.gov/fake/hyperion.zip')), patch.object(hyperion.time,'sleep'):
   result=hyperion.download_worker(api,[scene],d,lambda p:None,lambda:False,'prepare-label')
   self.assertEqual(result['completed_files'],1)
   self.assertTrue(any(e=='download-retrieve' for e,_ in calls))

 def test_resume_partial_hyperion_zip_with_http_range(self):
  buf=io.BytesIO()
  with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z: z.writestr('README.txt','resumable Hyperion data')
  payload=buf.getvalue();offset=25;captured={}
  class RangeResponse(Response):
   def __init__(self):
    super().__init__(payload[offset:],'https://dds.cr.usgs.gov/fake/hyperion.zip')
    self.status_code=206
    self.headers.update({'ETag':'"fixture-v1"','Content-Length':str(len(payload)-offset),'Content-Range':f'bytes {offset}-{len(payload)-1}/{len(payload)}'})
  def get(url,headers=None,**kwargs): captured.update(headers or {});return RangeResponse()
  with tempfile.TemporaryDirectory() as d:
   folder=Path(d);(folder/'hyperion.zip.part').write_bytes(payload[:offset])
   item={'entityId':SCENE['entityId'],'productId':101,'fileName':'hyperion.zip','url':'https://dds.cr.usgs.gov/fake/hyperion.zip'}
   from safety113 import atomic_json
   atomic_json(folder/'hyperion.zip.part.json',{'identity':SCENE['entityId']+':101','etag':'"fixture-v1"','total':len(payload),'catalogSize':0})
   with patch.object(hyperion.requests,'get',side_effect=get):
    result=hyperion._stream_download(item,folder,lambda:False,lambda p:None)
   self.assertEqual(captured.get('Range'),f'bytes={offset}-')
   self.assertEqual(captured.get('If-Range'),'"fixture-v1"')
   self.assertEqual((folder/'hyperion.zip').read_bytes(),payload)
   self.assertEqual(result['status'],'downloaded_and_verified')

 def test_duplicate_product_reuses_previous_m2m_label(self):
  payload=make_hyperion_zip();calls=[]
  def api(endpoint,data=None):
   calls.append((endpoint,data or {}))
   if endpoint=='download-request': return {'availableDownloads':[],'preparingDownloads':[],'duplicateProducts':{'101':'old-label'}}
   if endpoint=='download-search': return [{'downloadId':'old-1','entityId':SCENE['entityId'],'productId':101,'productName':'EO-1 Hyperion Level 1T Product Bundle','url':'https://dds.cr.usgs.gov/fake/hyperion.zip'}]
   raise AssertionError(endpoint)
  scene={'entityId':SCENE['entityId'],'selectedProductId':'101','options':hyperion._normalize_options(OPTIONS)}
  with tempfile.TemporaryDirectory() as d, patch.object(hyperion.requests,'get',return_value=Response(payload,'https://dds.cr.usgs.gov/fake/hyperion.zip')):
   result=hyperion.download_worker(api,[scene],d,lambda p:None,lambda:False,'retry-label')
   self.assertEqual(result['completed_files'],1)
   self.assertTrue(any(e=='download-search' for e,_ in calls))

 def test_direct_product_signatures(self):
  with tempfile.TemporaryDirectory() as d:
   hdf=Path(d)/'scene.hdf';hdf.write_bytes(b"\x0e\x03\x13\x01"+b"0"*20)
   tif=Path(d)/'scene.tif';tif.write_bytes(b"II*\x00"+b"0"*20)
   hyperion._validate_download_file(hdf);hyperion._validate_download_file(tif)
   bad=Path(d)/'bad.hdf';bad.write_bytes(b'not-hdf-file')
   with self.assertRaisesRegex(ValueError,'HDF4/HDF5 signature'):
    hyperion._validate_download_file(bad)

 def test_bulk_available_product_is_selectable(self):
  options=hyperion._normalize_options([{
   'id':22,'entityId':SCENE['entityId'],'productName':'EO-1 Hyperion L1T Product Bundle',
   'available':False,'bulkAvailable':True,'downloadSystem':'dds'
  }])
  self.assertEqual(len(options),1)
  self.assertTrue(options[0]['available'])
  self.assertFalse(options[0]['directAvailable'])
  self.assertEqual(options[0]['availabilityMode'],'bulk')
  secondary=hyperion._normalize_options([{
   'id':23,'entityId':SCENE['entityId'],'productName':'EO-1 Hyperion L1T BAND CLOUD DOWNLOADS',
   'available':False,'bulkAvailable':False,'downloadSystem':'dds',
   'secondaryDownloads':[{'id':231,'bandNumber':8,'bulkAvailable':True}]
  }])
  self.assertTrue(secondary[0]['available'])
  self.assertEqual(secondary[0]['availabilityMode'],'secondary')

 def test_reject_unavailable_product(self):
  scene={'entityId':SCENE['entityId'],'selectedProductId':'missing','options':hyperion._normalize_options(OPTIONS)}
  with tempfile.TemporaryDirectory() as d:
   with self.assertRaisesRegex(ValueError,'no longer available'):
    hyperion.download_worker(MockM2M(),[scene],d,lambda p:None,lambda:False,'test')

if __name__=='__main__': unittest.main(verbosity=2)
