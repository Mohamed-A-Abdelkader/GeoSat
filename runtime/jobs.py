"""Persistent download queue. No authentication secrets are stored in the queue.
Every retry uses a new output directory; validated files and resumable partials
are reused from the shared download cache, never from ambiguous output paths.
"""
import json,os,uuid,threading
from pathlib import Path
from datetime import datetime,timezone

def now():return datetime.now(timezone.utc).isoformat()
class Queue:
    def __init__(self,root):self.root=Path(root);self.lock=threading.RLock()
    def path(self,key):
        if not isinstance(key,str) or len(key)!=32 or any(c not in '0123456789abcdef' for c in key):raise ValueError('job id')
        return self.root/(key+'.json')
    def read(self,key):return json.loads(self.path(key).read_text(encoding='utf8'))
    def write(self,entry):
        with self.lock:
            self.root.mkdir(parents=True,exist_ok=True)
            p=self.path(entry['id']);tmp=p.with_suffix('.tmp')
            with tmp.open('w',encoding='utf8') as f:
                json.dump(entry,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
            os.replace(tmp,p)
    def create(self,q,selected,pool,dest):
        e=dict(id=uuid.uuid4().hex,created=now(),q=q,selected=selected,pool=pool,attempts=[],status='pending')
        self.write(e);return e
    def start(self,e,dest):
        e['status']='running';e['attempts'].append({'path':str(dest),'started':now()});self.write(e)
    def finish(self,e,state):
        status='stopped' if state.get('cancelled') else 'failed' if state.get('failed') or state.get('errors') else 'warning' if state.get('warnings') else 'complete'
        e['status']=status;e['attempts'][-1].update(status=status,finished=now(),errors=state.get('errors',0),issues=state.get('issues',[])[:12]);self.write(e)
    def list(self):
        entries=[]
        for p in self.root.glob('*.json'):
            try:
                e=self.read(p.stem);q=e['q'];a=e['attempts'][-1] if e['attempts'] else {}
                entries.append(dict(id=e['id'],created=e['created'],status='interrupted' if e['status']=='running' else e['status'],sensor=q['sensor'],product=q.get('product',''),scenes=len(e['selected']),path=a.get('path',''),attempts=len(e['attempts'])))
            except (OSError,ValueError,KeyError,TypeError):continue
        return sorted(entries,key=lambda e:e['created'],reverse=True)[:100]
