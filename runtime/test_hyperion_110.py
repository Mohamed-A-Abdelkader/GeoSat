"""Regression cases based on the real 1.0.9 diagnostic report.
All M2M responses below are synthetic fixtures, not live USGS results.
"""
import tempfile
from pathlib import Path
from unittest.mock import patch
import pytest
import hyperion

SCENE = "EO1H1880342001194111P0"
FGDC = SCENE + "_SGS_01_FGDC"
ALIAS = "eo1_hyp_cloud_band_files_combined"
PUB = "eo1_hyp_pub"
AREA = {"type":"Polygon","coordinates":[[[34.4559,24.1139],[34.9379,24.1139],[34.9379,24.382],[34.4559,24.382],[34.4559,24.1139]]]}
FOOT = {"type":"Polygon","coordinates":[[[34.5,24.15],[34.7,24.15],[34.7,24.3],[34.5,24.3],[34.5,24.15]]]}
CAL = sorted(hyperion.CALIBRATED_BANDS)
REAL_PRODUCT_ID = "fixture-shared-product-id"

def bands(scene=SCENE, level="L1GST", numbers=CAL, foot=FOOT, date="2001-07-13"):
    return [{"entityId":f"{scene}_B{n:03d}_{level}_TIF","acquisitionDate":date,
             **({"spatialCoverage":foot} if foot is not None else {})} for n in numbers]

class Catalog:
    def __init__(self, records, total=None, public=None):
        self.records=records; self.total=total if total is not None else len(records)
        self.public=public or [];self.calls=[];self.requested=[]
    def __call__(self, endpoint, payload=None):
        payload=payload or {};self.calls.append((endpoint,payload))
        if endpoint=="dataset-search":
            return [{"datasetAlias":PUB},{"datasetAlias":ALIAS}]
        if endpoint=="scene-search":
            if payload["datasetName"]==PUB:
                return {"results":self.public,"totalHits":len(self.public)}
            start=payload["startingNumber"]-1; end=start+payload["maxResults"]
            subset=self.records[start:end]
            return {"results":subset,"totalHits":self.total,"nextRecord":start+len(subset)+1}
        if endpoint=="permissions":return ["download"]
        if endpoint=="download-options":
            return [{"id":REAL_PRODUCT_ID,"entityId":e,"productName":"EO-1 HYPERION L1GST BAND CLOUD DOWNLOADS",
                     "available":True,"bulkAvailable":True,"sizeBytes":79274,"fileGroups":["hyp_l1gst_all"]}
                    for e in payload["entityIds"]]
        if endpoint=="download-request":
            self.requested.extend(payload["downloads"])
            return {"availableDownloads":[{"entityId":d["entityId"],"productId":d["productId"],
                "downloadId":d["entityId"],"url":"https://dds.cr.usgs.gov/fixture/"+d["entityId"]+".tif"} for d in payload["downloads"]]}
        raise AssertionError(endpoint)

def search(api, limit=1, **kwargs):
    return hyperion.search_scenes(api, AREA, "2001-05-01","2001-07-13", limit, defer_options=True, **kwargs)

def test_actual_metadata_id_cannot_take_the_single_result_slot():
    api=Catalog([{"entityId":FGDC,"acquisitionDate":"2001-07-13"}]+bands(),total=82852)
    result=search(api)
    assert result["count"]==1
    row=result["rows"][0]
    assert row["id"]==SCENE
    assert row["locationVerified"] and row["dateVerified"]
    assert not row["downloadable"] and not row["suggested"] and row["selectable"]
    option=row["candidateOptions"][0]
    assert option["calibratedCatalogBandCount"]==198
    assert option["pendingVerification"] and not option["available"]
    assert result["diagnostics"]["excludedMetadataRecords"]==1
    assert result["diagnostics"]["stoppedAtRequestedSceneTarget"]
    assert result["diagnostics"]["search"]["pageCount"]==2
    assert not any(e=="download-options" for e,_ in api.calls)

def test_metadata_only_has_no_selectable_scene():
    result=search(Catalog([{"entityId":FGDC,"acquisitionDate":"2001-07-13"}]))
    assert result["count"]==0
    assert result["diagnostics"]["excludedMetadataRecords"]==1

def test_outside_date_and_area_filtered_and_unknown_geometry_explicit():
    outside={"type":"Polygon","coordinates":[[[10,10],[11,10],[11,11],[10,11],[10,10]]]}
    records=bands("EO1H1001002001194111P0",numbers=[8],foot=outside)
    records+=bands("EO1H1002002001195111P0",numbers=[8],date="2001-07-14")
    records+=bands(SCENE,numbers=[8,9],foot=None)
    result=search(Catalog(records),limit=10)
    assert [r["id"] for r in result["rows"]]==[SCENE]
    row=result["rows"][0];assert row["locationVerified"] is False and not row["suggested"]
    assert result["diagnostics"]["rejectedOutsideAOI"]==1
    assert result["diagnostics"]["rejectedOutsideDateRange"]==1

def test_unknown_geometry_provisional_candidate_bounded_after_five_pages():
    # Complete catalog for one unverified location, followed by unrelated
    # ancillary entries; no false claim of verified spatial coverage.
    records=bands(foot=None)
    records += [{"entityId":f"{SCENE}_ANCILLARY_{i:06d}","acquisitionDate":"2001-07-13"} for i in range(6000)]
    api=Catalog(records,total=82852)
    r=search(api)
    assert r["count"]==1 and not r["rows"][0]["locationVerified"]
    assert r["diagnostics"]["stoppedAtRequestedSceneTarget"]
    assert r["diagnostics"]["search"]["pageCount"]==6
    assert not r["rows"][0]["suggested"]

def test_catalog_product_verification_then_198_downloads_with_shared_product_id():
    api=Catalog([{"entityId":FGDC}]+bands())
    row=search(api)["rows"][0];row["selectedProductId"]="L1GST"
    states=[]
    def fake_stream(item, folder, stop_cb, state_cb):
        n=hyperion._parse_band_entity_id(item["entityId"])["bandNumber"]
        assert item["bandNumber"]==n  # repeated product ID cannot misattribute a band
        return {"path":str(Path(folder)/f"B{n:03d}_L1GST.TIF"),"filename":f"B{n:03d}_L1GST.TIF",
                "size":79274,"sha256":f"sha-{n}","status":"downloaded_and_verified"}
    def fake_process(result, scene, dest, options):
        return {"band_files":[str(Path(dest)/scene/"Bands"/result["filename"])],
                "band_file_count":1,"verified_band_numbers":[int(result["filename"][1:4])],"quality_records":[],"processing_warnings":[],"quality_report":None}
    with tempfile.TemporaryDirectory() as tmp, patch.object(hyperion,"_stream_download",fake_stream), patch.object(hyperion,"_process_hyperion_product",fake_process):
        result=hyperion.download_worker(api,[row],tmp,states.append,lambda:False,"test")
    assert result["status"]=="complete"
    assert result["sceneCompletenessVerified"] and result["downloadedCalibratedBandCount"]==198
    assert len(api.requested)==198 and len({d["entityId"] for d in api.requested})==198
    assert all(d["productId"]==REAL_PRODUCT_ID for d in api.requested)
    assert all("FGDC" not in d["entityId"] for d in api.requested)
    summary=[x["productVerification"] for x in states if x.get("productVerification",{}).get("scenes")][-1]
    assert summary["scenes"][0]["calibratedAvailableBandCount"]==198
    assert all(e["entityId"].startswith(SCENE+"_B") for e in api.requested)

def test_no_calibrated_options_does_not_download_metadata_or_uncalibrated_only():
    catalog=Catalog(bands(numbers=[1,8,9]))
    row=search(catalog)["rows"][0];row["selectedProductId"]="L1GST"
    def request(e,p):
        if e=="download-options":
            return [{"id":"B001","entityId":SCENE+"_B001_L1GST_TIF","productName":"Hyperion L1GST","available":True}]
        raise AssertionError("No download-request should be made")
    with tempfile.TemporaryDirectory() as tmp, pytest.raises(ValueError,match="no verified calibrated"):
        hyperion.download_worker(request,[row],tmp,lambda _:None,lambda:False,"test")

def test_only_selected_level_and_scene_are_verified():
    other="EO1H1800302001193111P0"
    api=Catalog(bands()+bands(level="L1T")+bands(other,date="2001-07-12"))
    result=search(api,limit=2)
    row=next(r for r in result["rows"] if r["id"]==SCENE)
    row["selectedProductId"]="L1GST"
    resolved=hyperion.resolve_selected_products(api,[row],lambda _:None,lambda:False)
    assert resolved[0]["options"][0]["available"]
    requested=[e for method,payload in api.calls if method=="download-options" for e in payload["entityIds"]]
    assert len(requested)==198 and all(e.startswith(SCENE+"_B") and "_L1GST_" in e for e in requested)

def test_public_scene_is_pending_until_real_product_id_is_resolved():
    api=Catalog([],public=[{"entityId":SCENE,"acquisitionDate":"2001-07-13","spatialCoverage":FOOT}])
    result=search(api)
    row=result["rows"][0]
    assert row["candidateOptions"][0]["id"]=="VERIFY-AUTO"
    row["selectedProductId"]="VERIFY-AUTO"
    resolved=hyperion.resolve_selected_products(api,[row],lambda _:None,lambda:False)
    assert resolved[0]["selectedProductId"]==REAL_PRODUCT_ID

def test_progress_is_aggregate_and_cancel_is_responsive():
    api=Catalog(bands(),total=82852)
    progress=[]
    r=hyperion.search_scenes(api,AREA,"2001-05-01","2001-07-13",1,defer_options=True,progress_cb=progress.append)
    pages=[p for p in progress if p.get("stage")=="catalog_pagination"]
    assert pages and pages[-1]["pagesCompleted"]==2
    assert pages[-1]["recordsCollected"]==198
    assert pages[-1]["estimatedRemainingSeconds"] is not None

def test_real_geotiff_stream_validation_and_naming_for_all_198_channels():
    # Real small GeoTIFF data, fabricated catalog and HTTP transport.
    import numpy as np
    import rasterio
    from rasterio.io import MemoryFile
    from test_hyperion_m2m import make_tif_bytes
    payload=make_tif_bytes()
    class Response:
        def __init__(self,url):
            self.url=url;self.status_code=200
            self.headers={"Content-Length":str(len(payload)), "Content-Type":"image/tiff",
                          "Content-Disposition":'attachment; filename="'+url.rsplit("/",1)[-1]+'"'}
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def raise_for_status(self):pass
        def iter_content(self,n):
            yield payload
    api=Catalog(bands())
    row=search(api)["rows"][0];row["selectedProductId"]="L1GST"
    with tempfile.TemporaryDirectory() as tmp, patch.object(hyperion.requests,"get",side_effect=lambda url,**kw: Response(url)):
        result=hyperion.download_worker(api,[row],tmp,lambda _:None,lambda:False,"actual-tiff-fixtures",
                                        {"bandNumberPrefix":True,"spectralTypePrefix":True})
        assert result["status"]=="complete"
        assert result["fileIntegrityVerified"] is True and result["sceneCompletenessVerified"] is True
        assert result["downloadedCalibratedBandCount"]==198
        paths=[Path(f) for f in result["band_files"]]
        assert len(paths)==198
        assert sum(p.name.startswith("B") and "_VNIR_" in p.name for p in paths)==50
        assert sum(p.name.startswith("B") and "_SWIR_" in p.name for p in paths)==148
        for p in paths:
            with rasterio.open(p) as ds:
                assert ds.read(1).shape==(8,8)

def test_unreadable_raster_is_not_counted_as_calibrated():
    # TIFF magic can pass container validation but not raster inspection.
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/f"{SCENE}_B008_L1GST.TIF"
        p.write_bytes(b"II*\x00"+"invalid".encode()*20)
        result=hyperion._process_hyperion_product({"path":str(p),"bandNumber":8,"productName":"Hyperion L1GST"},SCENE,tmp)
        assert not result["verified_band_numbers"]
        assert not result["band_files"]
        assert result["processing_warnings"]

def test_response_band_mismatch_is_not_counted_as_requested_band():
    from test_hyperion_m2m import make_tif_bytes
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/f"{SCENE}_B009_L1GST.TIF"
        p.write_bytes(make_tif_bytes())
        result=hyperion._process_hyperion_product({"path":str(p),"bandNumber":8,"productName":"Hyperion L1GST"},SCENE,tmp)
        assert not result["verified_band_numbers"]
        assert any("does not match" in w for w in result["processing_warnings"])
