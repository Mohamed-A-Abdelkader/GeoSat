import threading
import time
import hyperion


def test_cancel_after_first_catalog_page_preserves_collected_scenes():
    stop = threading.Event()
    calls = []
    scene_id = "EO1H0250282017070110K2"
    def request(endpoint, payload):
        calls.append((endpoint, payload))
        if endpoint == "dataset-search":
            return [{"datasetAlias":"eo1_hyp_pub","datasetName":"EO-1 Hyperion"}]
        if endpoint == "scene-search":
            return {"results":[
                {"entityId":scene_id+"_B008_L1GST_TIF","displayId":scene_id+"_B008_L1GST_TIF",
                 "acquisitionDate":"2017-07-01"},
                {"entityId":scene_id+"_B009_L1GST_TIF","displayId":scene_id+"_B009_L1GST_TIF",
                 "acquisitionDate":"2017-07-01"},
            ],"totalHits":200,"nextRecord":3}
        raise AssertionError("No permission/options request should run after cancellation")
    def progress(value):
        if value.get("stage")=="catalog_pagination":
            stop.set()
    result=hyperion.search_scenes(request,
        {"type":"Polygon","coordinates":[[[-100,35],[-99,35],[-99,36],[-100,36],[-100,35]]]},
        "2017-01-01","2017-12-31",50,"auto",stop_cb=stop.is_set,progress_cb=progress)
    assert result["searchStatus"]=="cancelled"
    assert result["count"]==1
    assert result["diagnostics"]["cancelled"] is True
    assert all(not option.get("available") for option in result["rows"][0]["options"])
    assert not any(endpoint in ("permissions","download-options") for endpoint,_ in calls)


def test_user_result_limit_can_exceed_previous_200_scene_cap():
    scenes=[{"entityId":f"EO1HSCENE{i:05d}","displayId":f"EO1HSCENE{i:05d}",
             "acquisitionDate":"2017-07-01"} for i in range(205)]
    calls=[]
    active=0
    max_active=0
    active_lock=threading.Lock()
    def request(endpoint,payload):
        nonlocal active,max_active
        calls.append(endpoint)
        if endpoint=="dataset-search":
            return [{"datasetAlias":"eo1_hyp_pub","datasetName":"EO-1 Hyperion"}]
        if endpoint=="scene-search":
            return {"results":scenes,"totalHits":len(scenes),"nextRecord":len(scenes)+1}
        if endpoint=="permissions": return ["download"]
        if endpoint=="download-options":
            with active_lock:
                active+=1;max_active=max(max_active,active)
            time.sleep(.05)
            with active_lock: active-=1
            return []
        raise AssertionError(endpoint)
    result=hyperion.search_scenes(request,
        {"type":"Polygon","coordinates":[[[-100,35],[-99,35],[-99,36],[-100,36],[-100,35]]]},
        "2017-01-01","2017-12-31",500,"auto")
    assert result["count"]==205
    assert result["diagnostics"]["groupedAcquisitions"]==205
    assert 2<=max_active<=3
