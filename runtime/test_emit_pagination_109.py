import hyperspectral

class Response:
    status_code=200
    def __init__(self, entries): self.entries=entries
    def raise_for_status(self): pass
    def json(self): return {"feed":{"entry":self.entries}}


def test_emit_cmr_search_paginates_to_user_limit(monkeypatch):
    calls=[]
    def fake_get(url,params=None,headers=None,timeout=None):
        calls.append(dict(params or {}))
        if params.get('page_num')==1:
            return Response([{"producer_granule_id":f"EMIT_A{i}","links":[]} for i in range(2000)])
        return Response([{"producer_granule_id":"EMIT_LAST","links":[]}])
    monkeypatch.setattr(hyperspectral.requests,'get',fake_get)
    area={"type":"Polygon","coordinates":[[[-100,35],[-99,35],[-99,36],[-100,36],[-100,35]]]}
    result=hyperspectral.search_emit(area,'2022-08-09','2026-12-17','',2001,'emit_l2a')
    assert result['count']==2001
    assert [c['page_num'] for c in calls]==[1,2]
    assert result['pagination']['pagesFetched']==2
