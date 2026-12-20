"""Local service integration smoke; provider is deliberately mocked."""
import os,sys,tempfile,threading,time,json,urllib.request,io,zipfile
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from test_hyperion_112 import API,record,AOI
from test_hyperion_m2m import make_tif_bytes
def run():
 with tempfile.TemporaryDirectory() as tmp:
  os.environ["LOCALAPPDATA"]=tmp
  sys.argv.append("--dev")
  import app,hyperion
  app.root=Path(tmp)/"downloads"
  api=API([record(i,True) for i in range(4)])
  buf=io.BytesIO()
  sid=record(0)["displayId"].split("_")[0]
  raw=make_tif_bytes()
  with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
   for n in sorted(hyperion.CALIBRATED_BANDS):z.writestr(f"{sid}_B{n:03d}_L1T.TIF",raw)
  archive=buf.getvalue()
  failure=False
  calls=[]
  def req(endpoint,payload=None,stop_cb=None):
   p=payload or {};calls.append((endpoint,p))
   if failure and endpoint=="scene-search":raise ValueError("HTTP 500 fixture; token=PRIVATE_FIXTURE_TOKEN")
   if endpoint=="download-options":
    assert p["entityIds"]==["fixture-opaque-0"]
    return [{"id":"fixture-product","entityId":"fixture-opaque-0","productName":"L1T Product in GeoTiff format","available":True,"filesize":len(archive)}]
   if endpoint=="download-request":
    assert p["downloads"]==[{"entityId":"fixture-opaque-0","productId":"fixture-product"}]
    return {"availableDownloads":[{"entityId":"fixture-opaque-0","productId":"fixture-product","downloadId":"fixture-download","url":"https://dds.cr.usgs.gov/fixture/product.zip"}]}
   return api(endpoint,p)
  app._ensure_usgs_m2m=lambda stop_cb=None:None
  app._usgs_m2m_request=req
  class Response:
   status_code=200;url="https://dds.cr.usgs.gov/fixture/product.zip"
   headers={"Content-Length":str(len(archive)),"Content-Type":"application/zip","Content-Disposition":"attachment; filename=product.zip"}
   def __enter__(self):return self
   def __exit__(self,*args):return False
   def raise_for_status(self):pass
   def iter_content(self,n):yield archive
  server=ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
  app.origin="http://127.0.0.1:"+str(server.server_port)
  threading.Thread(target=server.serve_forever,daemon=True).start()
  def call(op,data=None):
   request=urllib.request.Request(app.origin+"/"+op,data=json.dumps(data or {}).encode(),headers={"Content-Type":"application/json","Origin":app.origin,"X-GeoSat":app.key})
   with urllib.request.urlopen(request,timeout=8) as r:
    return json.loads(r.read())
  def wait(op,active):
   for _ in range(1000):
    state=call(op)
    if state["status"] not in active:return state
    time.sleep(.02)
   raise AssertionError("timeout "+op)
  with urllib.request.urlopen(app.origin+"/index.html") as r:assert b"1.0.14" in r.read()
  params={"area":AOI,"start":"2003-01-01","end":"2003-12-31","limit":1,"allIntersecting":True,"levelPreference":"auto"}
  with patch.object(hyperion.requests,"get",return_value=Response()):
   started=call("hyperionSearchStart",params);state=wait("hyperionSearchStatus",("searching","stopping"))
   assert state["status"]=="complete",state
   assert state["searchId"]==started["searchId"] and len(state["rows"])==3
   assert not any(e=="download-options" for e,p in calls)
   row=next(x for x in state["rows"] if x["entityId"]=="fixture-opaque-0")
   call("hyperionDownload",{"ids":[row["id"]],"productChoices":{row["id"]:"VERIFY-AUTO"}})
   finished=wait("hyperionDownloadStatus",("downloading",))
   assert finished["status"]=="complete",finished
   assert finished["downloadedCalibratedBandCount"]==198
   failure=True
   call("hyperionSearchStart",params)
   failed=wait("hyperionSearchStatus",("searching","stopping"))
   assert failed["status"]=="failed" and "HTTP 500" in failed["error"] and "PRIVATE_FIXTURE_TOKEN" not in failed["error"]
   report=call("hyperionDiagnosticReport")
   assert "HTTP 500" in report["content"] and "PRIVATE_FIXTURE_TOKEN" not in report["content"]
   assert "1.0.14" in report["content"] and app.key not in report["content"]
  server.shutdown()
  print("PASS: local HTTP launch, async public search, all intersections, opaque provider ID, archive download, 198 decoded TIFFs, failure diagnostics/redaction.")
if __name__=="__main__":run()
