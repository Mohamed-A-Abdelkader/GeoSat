"""Production scene-first route regressions for GeoSat 1.0.12.
Coordinates and acquisition metadata transcribed from user-provided USGS
EarthExplorer records. API responses/product IDs and 198-band ZIP are fixtures,
not a claim of live M2M availability. Optional actual uploaded TIFFs are tested
when GEOSAT_HYPERION_SAMPLE_DIR is configured.
"""
import os, io, zipfile, hashlib
from pathlib import Path
from unittest.mock import patch
import pytest
import hyperion
from shapely.geometry import box, mapping, shape

ALIAS="eo1_hyp_pub"
SCENES=[
 ("EO1H1750432003205110PZ_PF1_01","2003/07/24",0,[(32.048795,24.927979),(32.122584,24.912964),(31.932409,24.130106),(31.859069,24.145053)]),
 ("EO1H1760412003196110PW_HGS_01","2003/07/15",0,[(30.904065,28.011396),(30.980134,27.996374),(30.78511,27.213841),(30.709574,27.228792)]),
 ("EO1H1770382003203110PY_HGS_01","2003/07/22",20,[(30.132684,32.083016),(30.21239,32.067805),(29.744898,30.264105),(29.666671,30.279121)]),
 ("EO1H1820392003270110PZ_SGS_01","2003/09/27",0,[(22.69854,30.58738),(22.776332,30.571989),(22.571636,29.791111),(22.494444,29.806412)]),
]
AOI=mapping(box(25,22,36,31.6))
def record(i,opaque=False):
    sid,date,cloud,points=SCENES[i]
    meta={"Entity ID":sid,"Acquisition Date":date,"Cloud Cover":cloud,"Processing Level":"L1T Product Available"}
    for k,(lon,lat) in zip(("NW","NE","SE","SW"),points):
        meta[k+" Corner Lat dec"]=lat;meta[k+" Corner Long dec"]=lon
    return {"entityId":f"fixture-opaque-{i}" if opaque else sid,"displayId":sid,"metadata":[{"fieldName":k,"value":v} for k,v in meta.items()]}
class API:
    def __init__(self,rows=None,empty_initial=False):
        self.rows=[record(i,True) for i in range(4)] if rows is None else rows
        self.calls=[];self.empty_initial=empty_initial
    def __call__(self,ep,p):
        self.calls.append((ep,p))
        if ep=="dataset-search":return [{"datasetAlias":ALIAS},{"datasetAlias":"eo1_hyp_cloud_band_files_combined"}]
        if ep=="permissions":return ["download"]
        if ep=="scene-search":
            assert p["datasetName"]==ALIAS
            if self.empty_initial and "spatialFilter" in p["sceneFilter"]:return {"totalHits":0,"results":[]}
            offset=p["startingNumber"]-1
            return {"totalHits":len(self.rows),"nextRecord":offset+3,"results":self.rows[offset:offset+2]}
        if ep=="scene-metadata":return {}
        raise AssertionError(ep)
def search(api,**kw):
    return hyperion.search_public_scenes(api,AOI,"2003-01-01","2003-12-31",**kw)
def test_all_intersections_real_four_metadata_records():
    api=API()
    result=search(api,limit=1,all_intersecting=True)
    assert result["count"]==3
    assert not result["diagnostics"]["truncated"]
    assert {x["displayId"] for x in result["rows"]}=={x[0] for x in SCENES[:3]}
    assert {x["cloud"] for x in result["rows"]}=={0.,20.}
    assert all(0<x["coverage"]<1 for x in result["rows"])
    assert result["diagnostics"]["rejectedOutsideAOI"]==1
    assert all(x["entityId"].startswith("fixture-opaque") for x in result["rows"])
    assert len([e for e,p in api.calls if e=="scene-search"])==2
    assert not any(e=="download-options" for e,p in api.calls)
    assert result["rows"][0]["candidateOptions"][0]["id"]=="VERIFY-AUTO"
def test_manual_limit_and_visibility():
    r=search(API(),limit=1)
    assert r["count"]==1 and r["diagnostics"]["truncated"]
def test_spatial_zero_falls_back_public_date_only():
    api=API(empty_initial=True)
    result=search(api,all_intersecting=True)
    assert result["count"]==3
    assert [x["route"] for x in result["diagnostics"]["attempts"]]==["geojson","mbr","date_only"]
def test_empty_public_not_false_no_match():
    with pytest.raises(hyperion.HyperionSearchError) as err:
        search(API(rows=[]))
    assert len(err.value.diagnostics["attempts"])==4
def test_dms_corners_and_bounds():
    row={"metadata":{"NW Corner Lat":"24°55'40.72\"N","NW Corner Long":"32°02'55.66\"E",
         "NE Corner Lat":"24°54'46.67\"N","NE Corner Long":"32°07'21.30\"E",
         "SE Corner Lat":"24°07'48.38\"N","SE Corner Long":"31°55'56.67\"E",
         "SW Corner Lat":"24°08'42.19\"N","SW Corner Long":"31°51'32.65\"E"}}
    assert hyperion._record_footprint(row,strict=True).area>0
    assert abs(hyperion._coordinate("108°19'19.51\"W",False)+108.322086)<.00001
    assert hyperion._coordinate("31°61'00\"E",False) is None
    assert hyperion._record_footprint({"bbox":[25,22,36,31.6]},strict=True) is None
def test_touch_only_and_tiny_area():
    r=record(0);foot=hyperion._record_footprint(r,strict=True)
    west,south,east,north=foot.bounds
    touch=mapping(box(west-1,south-1,west,north+1))
    res=hyperion.search_public_scenes(API([r]),touch,"2003-01-01","2003-12-31",all_intersecting=True)
    assert res["count"]==0
    interior=foot.representative_point()
    tiny=mapping(box(interior.x-.00001,interior.y-.00001,interior.x+.00001,interior.y+.00001))
    res=hyperion.search_public_scenes(API([r]),tiny,"2003-01-01","2003-12-31",all_intersecting=True)
    assert res["count"]==1 and res["rows"][0]["coverage"]>99
def test_cancellation_does_not_fake_complete():
    api=API()
    def stop():return len([x for x in api.calls if x[0]=="scene-search"])>=1
    r=search(api,all_intersecting=True,stop_cb=stop)
    assert r["searchStatus"]=="cancelled" and r["diagnostics"]["truncated"]
def test_duplicate_page_is_partial():
    api=API()
    def req(ep,p):
        if ep=="scene-search":return {"totalHits":4,"results":[record(0)]}
        return api(ep,p)
    r=search(req,all_intersecting=True)
    assert r["count"]==1 and r["diagnostics"]["truncated"]
def chosen_row(level="AUTO"):
    row=search(API([record(0,True)]))["rows"][0]
    row["selectedProductId"]="VERIFY-"+level
    return row
def test_real_provider_ids_archive_preferred_and_198_tiffs(tmp_path):
    row=chosen_row()
    from test_hyperion_m2m import make_tif_bytes
    data=make_tif_bytes()
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
        for n in sorted(hyperion.CALIBRATED_BANDS):
            z.writestr(f"{row['id']}_B{n:03d}_L1T.TIF",data)
    archive=buf.getvalue()
    calls=[];states=[]
    def req(ep,p):
        calls.append((ep,p))
        if ep=="download-options":
            assert p["entityIds"]==[row["entityId"]] and p["datasetName"]==ALIAS
            return [{"id":"fixture-group","entityId":row["entityId"],"productName":"EO1 Hyperion L1T All Files","available":True,"fileGroups":["real-from-response"]},
                    {"id":"fixture-archive","entityId":row["entityId"],"productName":"L1T Product in GeoTiff format","available":True,"filesize":len(archive)}]
        if ep=="download-request":
            assert p["downloads"]==[{"entityId":row["entityId"],"productId":"fixture-archive"}]
            return {"availableDownloads":[{"entityId":row["entityId"],"productId":"fixture-archive","downloadId":"fixture-download","url":"https://dds.cr.usgs.gov/fixture/product.zip"}]}
        raise AssertionError(ep)
    class Response:
        status_code=200
        url="https://dds.cr.usgs.gov/fixture/product.zip"
        headers={"Content-Length":str(len(archive)),"Content-Type":"application/zip","Content-Disposition":"attachment; filename=product.zip"}
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def raise_for_status(self):pass
        def iter_content(self,n):yield archive
    with patch.object(hyperion.requests,"get",return_value=Response()):
        result=hyperion.download_worker(req,[row],tmp_path,states.append,lambda:False,"fixture")
    assert result["status"]=="complete",result
    assert result["downloadedCalibratedBandCount"]==198 and result["sceneCompletenessVerified"]
    assert sum("_VNIR_" in x for x in result["band_files"])==50
    assert sum("_SWIR_" in x for x in result["band_files"])==148
    assert len([e for e,p in calls if e=="download-options"])==1
def test_500_is_unknown_not_absent():
    states=[]
    def req(ep,p):
        if ep=="download-options":raise ValueError("HTTP 500")
        if ep=="dataset-filters":return []
        raise AssertionError(ep)
    with pytest.raises(ValueError,match="availability unknown"):
        hyperion.resolve_selected_products(req,[chosen_row()],states.append,lambda:False)
    assert any("HTTP 500" in x.get("error","") for x in states[-1]["productVerification"]["batches"])
def test_group_fallback_real_group_identifier():
    row=chosen_row("L1GST")
    def req(ep,p):
        assert ep=="download-options"
        return [{"id":"group-fixture","entityId":row["entityId"],"productName":"EO1 Hyperion L1GST All Files","available":True,
                 "secondaryFileGroups":[{"id":"fixture-group-id"}]}] if p.get("includeSecondaryFileGroups") else []
    out=hyperion.resolve_selected_products(req,[row],lambda x:None,lambda:False)[0]
    assert out["options"][0]["fileGroupPlan"]["fileGroups"]==["fixture-group-id"]
def test_actual_user_tiffs():
    folder=Path(os.environ.get("GEOSAT_HYPERION_SAMPLE_DIR","/missing"))
    paths=sorted(folder.glob("EO1H1790412017011110P0_B*"))
    if len(paths)!=5:pytest.skip("External user TIFF fixture folder not configured")
    import rasterio
    from spectral_quality import inspect_raster_band,flag_exact_duplicates,parse_hyperion_band_number
    records=[]
    for p in paths:
        n=parse_hyperion_band_number(p.name)
        with rasterio.open(p) as ds:
            r=inspect_raster_band(ds,1,n,"standard")
        r.update(scene_id="fixture",filename=p.name,file_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
        records.append(r)
        if n==45:
            assert r["quality_status"]!="BAD",r
            assert r["background_pct"]>80 and r["nodata_pct"]<10,r
        else:
            assert r["quality_status"]=="UNCALIBRATED" and r["dominant_value_pct"]>99.5,r
    assert len([x for x in flag_exact_duplicates(records) if x.get("duplicate_of")])==3
