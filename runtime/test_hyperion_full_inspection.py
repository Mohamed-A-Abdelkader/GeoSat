
import tempfile
from pathlib import Path
from unittest.mock import patch

import hyperion


AREA = {
    "type": "Polygon",
    "coordinates": [[[-1.0, 30.0], [1.0, 30.0], [1.0, 32.0], [-1.0, 32.0], [-1.0, 30.0]]],
}
CALIBRATED = list(range(8, 58)) + list(range(77, 225))


def _band_entity(scene_id, band, level):
    return f"{scene_id}_B{band:03d}_{level}_TIF"


def test_parse_band_entity():
    parsed = hyperion._parse_band_entity_id("EO1H0250282017070110K2_B001_L1GST_TIF")
    assert parsed == {
        "sceneId": "EO1H0250282017070110K2",
        "bandNumber": 1,
        "processingLevel": "L1GST",
    }


def test_search_paginates_and_groups_full_acquisitions():
    scene_ids = [
        "EO1H0250282017070110K2",
        "EO1H0260282017071110K2",
        "EO1H0270282017072110K2",
    ]
    records = []
    for scene_id in scene_ids:
        for level in ("L1GST", "L1T"):
            for band in range(1, 243):
                entity = _band_entity(scene_id, band, level)
                records.append({"entityId": entity, "displayId": entity})

    calls = {"scene": [], "options": []}

    def request(endpoint, payload=None):
        payload = payload or {}
        if endpoint == "dataset-search":
            return [
                {"datasetAlias": "eo1_hyp_pub", "datasetName": "EO-1 Hyperion public"},
                {"datasetAlias": "eo1_hyp_cloud_band_files_combined", "datasetName": "EO-1 Hyperion cloud band files"},
            ]
        if endpoint == "scene-search":
            calls["scene"].append(dict(payload))
            if payload["datasetName"] == "eo1_hyp_pub":
                return {"results": [], "totalHits": 0}
            start = int(payload.get("startingNumber", 1))
            size = min(int(payload.get("maxResults", 100)), 50)  # emulate an API-side page cap
            page = records[start - 1:start - 1 + size]
            next_record = start + len(page)
            return {"results": page, "totalHits": len(records), "nextRecord": next_record}
        if endpoint == "permissions":
            return ["Download"]
        if endpoint == "download-options":
            calls["options"].append(len(payload.get("entityIds") or []))
            out = []
            for entity in payload.get("entityIds") or []:
                parsed = hyperion._parse_band_entity_id(entity)
                level = parsed["processingLevel"]
                out.append({
                    "id": "OPT-" + entity,
                    "productId": "OPT-" + entity,
                    "entityId": entity,
                    "productName": f"EO-1 HYPERION {level} BAND CLOUD DOWNLOADS",
                    "available": True,
                    "bulkAvailable": True,
                    "downloadSystem": "USGS",
                    "sizeBytes": 80000,
                    "fileGroups": [f"hyp_{level.lower()}_all"],
                })
            return out
        raise AssertionError(f"Unexpected endpoint: {endpoint}")

    result = hyperion.search_scenes(
        request, AREA, "2017-03-01", "2017-03-13", limit=50, level_preference="auto"
    )
    assert result["count"] == 3
    assert result["catalogRecordsReturned"] == 1452
    assert result["diagnostics"]["search"]["pageCount"] == 31  # public collection + cloud-band collection
    assert len(calls["scene"]) == 31  # public alias + thirty capped pages of cloud-band records
    assert len(calls["options"]) == 15  # 100-entity option batches
    first = next(row for row in result["rows"] if row["id"] == scene_ids[0])
    assert first["date"] == "2017-03-11"
    assert len(first["options"]) == 2
    l1gst = next(option for option in first["options"] if option["id"] == "L1GST")
    assert l1gst["catalogBandCount"] == 242
    assert l1gst["availableBandCount"] == 242
    assert l1gst["calibratedAvailableBandCount"] == 198
    assert l1gst["missingCalibratedAvailableBands"] == []
    assert len(l1gst["bandItems"]) == 242
    assert l1gst["bandItems"][0]["selectedProductId"].startswith("OPT-")



def test_scene_search_paginates_when_total_hits_is_omitted():
    records = [{"entityId": f"EO1H025028200100{i:03d}"} for i in range(1, 121)]
    calls = []
    def request(endpoint, payload=None):
        payload = payload or {}
        calls.append(dict(payload))
        start = int(payload.get("startingNumber", 1))
        size = min(int(payload.get("maxResults", 100)), 50)
        return {"results": records[start - 1:start - 1 + size]}
    rows, diag = hyperion._scene_search_pages(request, "eo1_hyp_pub", {"datasetName":"eo1_hyp_pub"})
    assert len(rows) == 120
    assert diag["pageCount"] == 4  # 50 + 50 + 20 + final empty page
    assert diag["totalHitsKnown"] is False

def _make_group(band_numbers):
    scene_id = "EO1H0250282017070110K2"
    band_items = []
    for band in band_numbers:
        entity = _band_entity(scene_id, band, "L1GST")
        option = {
            "id": "OPT-" + entity,
            "apiId": "OPT-" + entity,
            "entityId": entity,
            "productName": "EO-1 HYPERION L1GST BAND CLOUD DOWNLOADS",
            "available": True,
            "directAvailable": True,
            "spectral": True,
            "sizeBytes": 80000,
            "bandNumber": band,
        }
        band_items.append({
            "entityId": entity,
            "bandNumber": band,
            "selectedProductId": option["id"],
            "selectedOption": option,
            "downloadable": True,
            "options": [option],
        })
    group = {
        "id": scene_id,
        "entityId": scene_id,
        "selectedProductId": "L1GST",
        "options": [{
            "id": "L1GST",
            "apiId": "L1GST",
            "entityId": scene_id,
            "productName": "EO-1 Hyperion L1GST full band set",
            "available": True,
            "spectral": True,
            "bandItems": band_items,
            "catalogBandNumbers": list(band_numbers),
            "availableBandNumbers": list(band_numbers),
            "requestedBandNumbers": list(band_numbers),
            "catalogBandCount": len(band_numbers),
            "availableBandCount": len(band_numbers),
            "calibratedAvailableBandCount": len(set(band_numbers) & set(CALIBRATED)),
            "expectedCalibratedBandCount": 198,
        }],
    }
    return group


def _fake_download_request(downloads):
    available = []
    for index, item in enumerate(downloads):
        available.append({
            "downloadId": f"D{index}",
            "entityId": item["entityId"],
            "productId": item["productId"],
            "productName": "Hyperion band",
            "url": "https://example.invalid/download/" + str(index),
        })
    return {"availableDownloads": available, "preparingDownloads": [], "failed": []}


def test_one_band_is_never_reported_as_complete():
    group = _make_group([1])
    states = []

    def request(endpoint, payload=None):
        if endpoint == "download-request":
            assert len(payload["downloads"]) == 1
            return _fake_download_request(payload["downloads"])
        raise AssertionError(f"Unexpected endpoint: {endpoint}")

    def fake_stream(item, folder, stop_cb, state_cb):
        return {
            "path": str(Path(folder) / "B001_L1GST.TIF"),
            "filename": "B001_L1GST.TIF",
            "size": 79274,
            "sha256": "abc123",
            "status": "downloaded_and_verified",
        }

    def fake_process(file_result, scene_id, destination, options):
        return {
            "band_files": [str(Path(destination) / scene_id / "Bands" / "B001_VNIR_UNCALIBRATED_test.tif")],
            "band_file_count": 1, "verified_band_numbers": [int(file_result["filename"][1:4])],
            "quality_records": [],
            "processing_warnings": [],
            "quality_report": None,
        }

    with tempfile.TemporaryDirectory() as tmp, \
         patch.object(hyperion, "_stream_download", fake_stream), \
         patch.object(hyperion, "_process_hyperion_product", fake_process):
        result = hyperion.download_worker(request, [group], tmp, states.append, lambda: False, "test")
    assert result["status"] == "partial"
    assert result["completed_files"] == 1
    assert result["total_files"] == 1
    assert result["downloadedCalibratedBandCount"] == 0
    assert len(result["missingCalibratedBandNumbers"]) == 198
    assert result["sceneCompletenessVerified"] is False
    assert result["fileIntegrityVerified"] is True


def test_all_198_calibrated_bands_can_be_verified_complete():
    group = _make_group(CALIBRATED)
    downloads = []

    def request(endpoint, payload=None):
        if endpoint == "download-request":
            downloads.extend(payload["downloads"])
            return _fake_download_request(payload["downloads"])
        raise AssertionError(f"Unexpected endpoint: {endpoint}")

    def fake_stream(item, folder, stop_cb, state_cb):
        band = hyperion._parse_band_entity_id(item["entityId"])["bandNumber"]
        return {
            "path": str(Path(folder) / f"B{band:03d}_L1GST.TIF"),
            "filename": f"B{band:03d}_L1GST.TIF",
            "size": 79274,
            "sha256": f"sha-{band}",
            "status": "downloaded_and_verified",
        }

    def fake_process(file_result, scene_id, destination, options):
        name = Path(file_result["filename"]).name
        return {
            "band_files": [str(Path(destination) / scene_id / "Bands" / name.replace("_L1GST", "_VNIR_VALID_L1GST"))],
            "band_file_count": 1, "verified_band_numbers": [int(file_result["filename"][1:4])],
            "quality_records": [],
            "processing_warnings": [],
            "quality_report": None,
        }

    with tempfile.TemporaryDirectory() as tmp, \
         patch.object(hyperion, "_stream_download", fake_stream), \
         patch.object(hyperion, "_process_hyperion_product", fake_process):
        result = hyperion.download_worker(request, [group], tmp, lambda patch: None, lambda: False, "test")
    assert len(downloads) == 198
    assert result["status"] == "complete"
    assert result["completed_files"] == 198
    assert result["downloadedCalibratedBandCount"] == 198
    assert result["missingCalibratedBandNumbers"] == []
    assert result["sceneCompletenessVerified"] is True


def test_retrieve_waits_for_every_request_batch():
    band_numbers=list(range(8,68))  # 50 calibrated VNIR + 10 uncalibrated edge channels
    group=_make_group(band_numbers)
    labels={}
    poll_count={"label-001":0,"label-002":0}

    def request(endpoint,payload=None):
        payload=payload or {}
        if endpoint=="download-request":
            label=payload["label"]
            batch=payload["downloads"]
            labels[label]=batch
            preparing=[]
            for i,item in enumerate(batch):
                preparing.append({"downloadId":label+"-"+str(i),"entityId":item["entityId"],
                                  "productId":item["productId"],"status":"preparing"})
            return {"availableDownloads":[],"preparingDownloads":preparing,"failed":[]}
        if endpoint=="download-retrieve":
            label=payload["label"]
            poll_count[label]+=1
            batch=labels[label]
            if label=="label-001" and poll_count[label]<4:
                preparing=[{"downloadId":label+"-"+str(i),"entityId":item["entityId"],
                            "productId":item["productId"],"status":"preparing"}
                           for i,item in enumerate(batch)]
                return {"available":[],"preparingDownloads":preparing,"requested":[],"failed":[]}
            available=[]
            for i,item in enumerate(batch):
                available.append({"downloadId":label+"-"+str(i),"entityId":item["entityId"],
                                  "productId":item["productId"],"url":"https://example.invalid/"+label+"/"+str(i)})
            return {"available":available,"preparingDownloads":[],"requested":[],"failed":[]}
        raise AssertionError(endpoint)

    def fake_stream(item,folder,stop_cb,state_cb):
        band=hyperion._parse_band_entity_id(item["entityId"])["bandNumber"]
        return {"path":str(Path(folder)/f"B{band:03d}.TIF"),"filename":f"B{band:03d}.TIF",
                "size":1000,"sha256":f"sha-{band}","status":"downloaded_and_verified"}

    def fake_process(file_result,scene_id,destination,options):
        return {"band_files":[str(Path(destination)/scene_id/"Bands"/file_result["filename"])],
                "band_file_count":1, "verified_band_numbers": [int(file_result["filename"][1:4])],"quality_records":[],"processing_warnings":[],"quality_report":None}

    with tempfile.TemporaryDirectory() as tmp, \
         patch.object(hyperion,"_stream_download",fake_stream), \
         patch.object(hyperion,"_process_hyperion_product",fake_process):
        result=hyperion.download_worker(request,[group],tmp,lambda patch:None,lambda:False,"label")
    assert result["downloadRequestSummary"]["requestBatchCount"]==2
    assert poll_count["label-001"]>=4
    assert poll_count["label-002"]>=1
    assert result["completed_files"]==60
    assert result["downloadRequestSummary"]["resolvedDownloadCount"]==60
    assert result["status"]=="partial"  # 50/198 calibrated channels are not a complete scene


if __name__ == "__main__":
    for test in (
        test_parse_band_entity,
        test_search_paginates_and_groups_full_acquisitions,
        test_scene_search_paginates_when_total_hits_is_omitted,
        test_one_band_is_never_reported_as_complete,
        test_all_198_calibrated_bands_can_be_verified_complete,
        test_retrieve_waits_for_every_request_batch,
    ):
        test()
        print(test.__name__, "PASS")


def test_public_and_cloud_band_collections_are_merged_for_full_inspection():
    scene_id="EO1H0250282017031310K2"
    scene_entity=scene_id
    band_entities=[_band_entity(scene_id,band,"L1GST") for band in (8,9)]
    def request(endpoint,payload=None):
        payload=payload or {}
        if endpoint=="dataset-search":
            return [
                {"datasetAlias":"eo1_hyp_pub","datasetName":"EO-1 Hyperion public"},
                {"datasetAlias":"eo1_hyp_cloud_band_files_combined","datasetName":"EO-1 Hyperion cloud bands"},
            ]
        if endpoint=="scene-search":
            if payload["datasetName"]=="eo1_hyp_pub":
                return {"results":[{"entityId":scene_entity,"displayId":scene_entity,"processingLevel":"L1GST","acquisitionDate":"2017-03-13"}],"totalHits":1}
            return {"results":[{"entityId":e,"displayId":e,"acquisitionDate":"2017-03-13"} for e in band_entities],"totalHits":2}
        if endpoint=="permissions": return ["download"]
        if endpoint=="download-options":
            ds=payload["datasetName"]
            if ds=="eo1_hyp_pub":
                return [{"id":"ARCHIVE-1","productId":"ARCHIVE-1","entityId":scene_entity,
                         "productName":"EO-1 Hyperion L1GST full band archive","available":True,
                         "downloadSystem":"USGS","fileGroups":["hyp_l1gst_all"]}]
            return [{"id":"OPT-"+e,"productId":"OPT-"+e,"entityId":e,
                     "productName":"EO-1 Hyperion L1GST band cloud downloads","available":True,
                     "downloadSystem":"USGS","fileGroups":["hyp_l1gst_all"]} for e in payload["entityIds"]]
        raise AssertionError(endpoint)
    result=hyperion.search_scenes(request,AREA,"2017-03-13","2017-03-13",limit=10)
    assert result["count"]==1
    assert set(result["datasets"])=={"eo1_hyp_pub","eo1_hyp_cloud_band_files_combined"}
    row=result["rows"][0]
    assert set(row["datasets"])==set(result["datasets"])
    band_set=next(o for o in row["options"] if o["id"]=="L1GST")
    assert band_set["catalogBandNumbers"]==[8,9]
    assert band_set["sourceDatasets"]==["eo1_hyp_cloud_band_files_combined"]
    archive=next(o for o in row["options"] if o["id"]=="ARCHIVE-1")
    assert archive["available"] is True
