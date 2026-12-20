"""Regression of real 1.0.10 diagnostics with synthetic provider responses."""
import json, tempfile, zipfile
from pathlib import Path
from unittest.mock import patch
import pytest
import hyperion
import hyperion_coverage
from test_hyperion_110 import Catalog, bands, SCENE, FGDC, AREA, FOOT, ALIAS, CAL, search

def test_strict_search_excludes_unknown_and_outside():
    unknown=bands(foot=None)
    other=bands("EO1H1001002001194111P0",foot={"type":"Polygon","coordinates":[[[10,10],[11,10],[11,11],[10,11],[10,10]]]})
    r=search(Catalog(unknown+other), require_verified_location=True)
    assert r["count"]==0
    assert r["diagnostics"]["footprintVerification"]["excludedUnverified"]==1
    assert r["diagnostics"]["rejectedOutsideAOI"]==1

def test_official_coverage_recovers_exact_scene():
    r=search(Catalog(bands(foot=None)),require_verified_location=True,
             coverage_index={"status":"loaded","matches":{SCENE:FOOT}})
    assert r["count"]==1
    row=r["rows"][0]
    assert row["locationVerified"] and row["coverage"]>0 and row["foot"]
    assert row["footprintSource"]=="USGS coverage shapefile"

def test_full_scene_metadata_recovers_geometry():
    api=Catalog(bands(foot=None)+[{"entityId":FGDC,"acquisitionDate":"2001-07-13"}])
    def request(ep,payload=None):
        if ep=="scene-metadata":
            return {"entityId":FGDC,"spatialCoverage":FOOT}
        return api(ep,payload)
    r=search(request,require_verified_location=True)
    assert r["count"]==1 and r["rows"][0]["footprintSource"]=="USGS scene-metadata"

def test_shapefile_fallback_reads_real_zip_with_wgs84_polygon(tmp_path):
    import shapefile
    from rasterio.crs import CRS
    p=tmp_path/"eo1_hyp_pub"
    with shapefile.Writer(str(p),shapeType=shapefile.POLYGON) as w:
        w.field("ENTITY_ID","C",60)
        w.poly([list(reversed(FOOT["coordinates"][0]))]);w.record(SCENE)
        w.poly([[[10,10],[10,11],[11,11],[11,10],[10,10]]]);w.record("EO1H1001002001194111P0")
    p.with_suffix(".prj").write_text(CRS.from_epsg(4326).to_wkt())
    z=tmp_path/"coverage.zip"
    with zipfile.ZipFile(z,"w") as archive:
        for ext in (".shp",".shx",".dbf",".prj"):archive.write(p.with_suffix(ext),p.with_suffix(ext).name)
    r=hyperion_coverage.read_coverage(z,AREA,"2001-05-01","2001-07-13")
    assert set(r["matches"])=={SCENE} and r["recognizedRecords"]==2

def test_http500_probe_then_parent_group_198_real_tiffs(tmp_path):
    from test_hyperion_m2m import make_tif_bytes
    from spectral_quality import parse_hyperion_band_number
    api=Catalog([{"entityId":FGDC,"acquisitionDate":"2001-07-13"}]+bands(numbers=range(1,243)))
    row=search(api,require_verified_location=True)["rows"][0];row["selectedProductId"]="L1GST"
    assert row["options"][0]["parentRefs"]==[{"entityId":FGDC,"datasetName":ALIAS}]
    calls=[];st=[]
    def request(ep,p):
        calls.append((ep,p))
        if ep=="download-options":
            if p["entityIds"]==[FGDC]:
                return [{"id":"actual-parent-product","entityId":FGDC,"productName":"EO-1 HYPERION L1GST BAND CLOUD DOWNLOADS","available":True,
                         "fileGroups":["hyp_l1gst_all"]}]
            raise ValueError("USGS download-options HTTP 500")
        if ep=="scene-list-add":
            assert p["entityIds"]==[FGDC] and p["listId"].startswith("GeoSat-")
            return {}
        if ep=="scene-list-remove":return {}
        if ep=="download-request":
            assert "downloads" not in p
            assert p["dataGroups"][0]["fileGroups"]==["hyp_l1gst_all"]
            # Simulate an archive returning every band plus an unrelated asset.
            return {"availableDownloads":[{"entityId":FGDC,"productId":"same","downloadId":str(n),
                        "url":f"https://dds.cr.usgs.gov/fixture/{SCENE}_B{n:03d}_L1GST.TIF"}
                       for n in range(1,243)]+[{"entityId":"unrelated","url":"https://dds.cr.usgs.gov/fixture/EO1HOTHER_B008_L1GST.TIF"}]}
        raise AssertionError(ep)
    data=make_tif_bytes()
    class Response:
        def __init__(self,url):
            self.url=url;self.status_code=200;self.headers={"Content-Length":str(len(data)),"Content-Type":"image/tiff"}
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def raise_for_status(self):pass
        def iter_content(self,n):yield data
    with patch.object(hyperion.requests,"get",side_effect=lambda url,**kw:Response(url)):
        result=hyperion.download_worker(request,[row],tmp_path,st.append,lambda:False,"fixture",
                                       {"bandNumberPrefix":True,"spectralTypePrefix":True})
    assert result["status"]=="complete",result.get("message")
    assert result["downloadedCalibratedBandCount"]==198
    assert len(result["band_files"])==198 and result["sceneCompletenessVerified"]
    assert all(Path(f).exists() for f in result["band_files"])
    assert len([x for x in result["band_files"] if "_VNIR_" in x])==50
    assert len([x for x in result["band_files"] if "_SWIR_" in x])==148
    assert all(len(p["entityIds"])==1 for e,p in calls if e=="download-options")
    assert any(s.get("productVerification",{}).get("scenes",[{}]) and s["productVerification"]["scenes"][0].get("fileGroupPlan") for s in st if "productVerification" in s)

def test_all_500_is_not_reported_as_bands_unavailable():
    row=search(Catalog(bands()))["rows"][0];row["selectedProductId"]="L1GST"
    calls=[];states=[]
    def request(ep,p):
        calls.append((ep,p));raise ValueError("USGS download-options HTTP 500")
    with pytest.raises(ValueError,match="availability unknown"):
        hyperion.resolve_selected_products(request,[row],states.append,lambda:False)
    assert len(calls)<=4
    assert all(len(p["entityIds"])==1 for _,p in calls)
    assert all("HTTP 500" in b["error"] for b in states[-1]["productVerification"]["batches"])

def test_group_only_b001_cannot_pass_or_transfer(tmp_path):
    api=Catalog([{"entityId":FGDC}]+bands(numbers=range(1,243)))
    row=search(api)["rows"][0];row["selectedProductId"]="L1GST"
    def request(ep,p):
        if ep=="download-options":
            if p["entityIds"]==[FGDC]:
                return [{"id":"parent","entityId":FGDC,"productName":"Hyperion L1GST","available":True,"fileGroups":["hyp_l1gst_all"]}]
            raise ValueError("HTTP 500")
        if ep=="download-request":return {"availableDownloads":[{"entityId":FGDC,"url":f"https://dds.cr.usgs.gov/{SCENE}_B001_L1GST.TIF"}]}
        if ep=="download-retrieve":return {}
        if ep in ("scene-list-add","scene-list-remove"):return {}
        raise AssertionError(ep)
    states=[]
    with patch.object(hyperion.time,"sleep",lambda _:None),patch.object(hyperion,"_stream_download") as stream:
        with pytest.raises(RuntimeError,match="did not return any ready"):
            hyperion.download_worker(request,[row],tmp_path,states.append,lambda:False,"fixture")
        stream.assert_not_called()
    assert any(s.get("downloadRequestSummary",{}).get("resolvedDownloadCount")==0 for s in states)

def test_coverage_targeted_catalog_filter_validates_returned_scene_ids():
    wrong="EO1H0100112001194111PP"
    records=bands(wrong,foot=None)
    target=bands(foot=None)
    api=Catalog(records,total=50199)
    def request(ep,p=None):
        p=p or {}
        if ep=="dataset-filters":return [{"id":"real-field","fieldLabel":"File Name"}]
        if ep=="scene-search" and p.get("sceneFilter",{}).get("metadataFilter"):
            assert p["sceneFilter"]["metadataFilter"]["childFilters"][0]["value"]==SCENE+"%"
            return {"results":target+[{"entityId":FGDC}],"totalHits":199}
        return api(ep,p)
    result=search(request, require_verified_location=True,
                  coverage_index=lambda:{"status":"loaded","matches":{SCENE:FOOT}})
    assert [r["id"] for r in result["rows"]]==[SCENE]
    assert result["diagnostics"]["footprintVerification"]["targetedMetadataSearch"]["returnedMatchingRecords"]==199

def test_bounding_rectangle_alone_not_exact_footprint():
    rec=bands(foot=None)
    for r in rec:r["bbox"]=[34.5,24.15,34.7,24.3]
    result=search(Catalog(rec),require_verified_location=True)
    assert result["count"]==0
    assert result["diagnostics"]["footprintVerification"]["excludedUnverified"]==1
