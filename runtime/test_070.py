import tempfile,threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import patch
import core,edition,jobs
from shapely.geometry import box,mapping
DATA=b'abcdefghij'*1000
class Server(BaseHTTPRequestHandler):
    received=[];mode='normal'
    def log_message(self,*a):pass
    def do_GET(self):
        r=self.headers.get('Range');v=self.headers.get('If-Range');self.received.append((r,v))
        if r and self.mode!='ignore':
            start=int(r.split('=')[1].split('-')[0]); self.send_response(206)
            self.send_header('Content-Range',f'bytes {start}-{len(DATA)-1}/{len(DATA)}');data=DATA[start:]
        else:self.send_response(200);data=DATA
        self.send_header('ETag','"v2"' if self.mode=='changed' else '"v1"');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
def test_transfer():
    srv=ThreadingHTTPServer(('127.0.0.1',0),Server);t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'file.dat';url=f'http://127.0.0.1:{srv.server_port}/file';tick=lambda *_:None
            p.with_suffix('.part').write_bytes(DATA[:200]);p.with_suffix('.etag').write_text('"v1"')
            Server.mode='normal';edition.transfer(url,p,{},tick);assert p.read_bytes()==DATA and Server.received[-1]==('bytes=200-','"v1"')
            p.with_suffix('.part').write_bytes(b'bad');p.with_suffix('.etag').write_text('"v1"');Server.mode='ignore';edition.transfer(url,p,{},tick);assert p.read_bytes()==DATA
            p.with_suffix('.part').write_bytes(DATA[:200]);p.with_suffix('.etag').write_text('"v1"');Server.mode='changed'
            try:edition.transfer(url,p,{},tick)
            except ValueError:pass
            else:raise AssertionError('changed validator must be rejected')
            assert not p.with_suffix('.part').exists();Server.mode='normal';edition.transfer(url,p,{},tick);assert p.read_bytes()==DATA
    finally:srv.shutdown();srv.server_close()
def test_queue():
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp);q=jobs.Queue(p/'Jobs');entry=q.create({'sensor':'s2','product':'l2a'},[{'id':'one'}],[{'id':'one'}],p/'first');q.start(entry,p/'first');assert q.list()[0]['status']=='interrupted'
        restored=jobs.Queue(p/'Jobs');e=restored.read(entry['id']);restored.start(e,p/'second');restored.finish(e,{'errors':0,'warnings':['coverage']});assert restored.list()[0]['status']=='warning';assert len(restored.read(e['id'])['attempts'])==2
        restored.start(e,p/'third');restored.finish(e,{'errors':0});assert restored.list()[0]['status']=='complete'
def test_hls():
    q={'sensor':'s2','provider':'hls','mode':'all'};assert len(core.wanted('s2','all',[],q))==13 and 'B10' in core.wanted('s2','all',[],q)
    assert len(core.wanted('l','all',[],dict(q,sensor='l')))==10
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/'test.json';core.write(p,{'a':1});core.write(p,{'a':2});assert p.read_text().count('2')==1 and len(list(p.parent.iterdir()))==1
if __name__=='__main__':
    for test in (test_transfer,test_queue,test_hls):test();print(test.__name__,'PASS')
