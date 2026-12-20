"""Regression tests for EMIT catalog coverage and streamed link checks."""
import types, unittest, contextlib, io
from shapely.geometry import shape
import hyperspectral as emit, hyper_review as review
BASE='https://data.lpdaac.earthdatacloud.nasa.gov/lp-prod-protected/EMITL2ARFL.001/EMIT_L2A_RFL_001_20260101T123456_12345_001/'
STEM='EMIT_L2A_RFL_001_20260101T123456_12345_001'
AOI={'type':'Polygon','coordinates':[[[30,20],[32,20],[32,22],[30,22],[30,20]]]}
def row(id,polygon,links,cloud=None,date='2026-01-01T12:34:56Z'):
 return dict(id=id,polygon=polygon,links=links,start=date,cloud=cloud)
class Tests(unittest.TestCase):
 def test_intersections(self):
  link=BASE+STEM+'.nc'
  a=row(STEM, [['20 30 20 31 22 31 22 30 20 30']],[link])
  b=row('unknown',[],[])
  c=row('outside',[['20 33 20 34 22 34 22 33 20 33']],[])
  d=row('antimeridian',[['0 179 0 -179 1 -179 1 179 0 179']],[])
  result=review.annotate([a,b,c,d],AOI,'2026-01-01','2026-12-31')
  r=a['review']; self.assertAlmostEqual(r['coverage'],50.0,places=2);self.assertIsNone(r['cloud'])
  self.assertEqual(r['score_weight'],85);self.assertEqual(len(r['files']),3);self.assertEqual(sum(f['derived'] for f in r['files']),2)
  self.assertTrue(r['suggested']);self.assertEqual(result[0]['id'],STEM)
  self.assertIsNone(b['review']['coverage']);self.assertIsNone(d['review']['coverage']);self.assertEqual(c['review']['coverage'],0)
  self.assertFalse(b['review']['suggested'])
 def test_hole(self):
  a=shape({'type':'Polygon','coordinates':[[[0,0],[2,0],[2,2],[0,2],[0,0]],[[0.5,0.5],[1.5,0.5],[1.5,1.5],[0.5,1.5],[0.5,0.5]]]})
  full=shape({'type':'Polygon','coordinates':[[[0,0],[2,0],[2,2],[0,2],[0,0]]]})
  self.assertAlmostEqual(review.spherical_area(a)/review.spherical_area(full),0.75,places=3)
 def test_preflight(self):
  original=emit._emit_request
  @contextlib.contextmanager
  def fake(url,token,headers,**kwargs):
   self.assertEqual(headers['Range'],'bytes=0-7')
   if 'RFLUNCERT' in url:yield types.SimpleNamespace(status_code=403,url=url,headers={},raw=io.BytesIO(b''))
   elif 'MASK' in url:yield types.SimpleNamespace(status_code=200,url=url,headers={'Content-Length':'200','Content-Type':'text/html'},raw=io.BytesIO(b'<html>no'))
   else:yield types.SimpleNamespace(status_code=206,url=url,headers={'Content-Range':'bytes 0-7/123456'},raw=io.BytesIO(emit.HDF5_SIGNATURE))
  emit._emit_request=fake
  try:
   result=review.preflight(row(STEM,[],[BASE+STEM+'.nc']),'test-token')
   self.assertEqual(result['known'],1);self.assertEqual(result['bytes'],123456);self.assertEqual(result['reachable'],1)
   self.assertEqual([f['status'] for f in result['files']],['reachable','auth','unexpected'])
   self.assertEqual(review.preflight(row(STEM,[],[BASE+STEM+'.nc']),'')['known'],0)
  finally:emit._emit_request=original
if __name__ == '__main__':
    unittest.main()
