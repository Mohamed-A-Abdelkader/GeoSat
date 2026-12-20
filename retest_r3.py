"""R3 Windows portability rerun. No original source files are written."""
from pathlib import Path
import os, sys, subprocess, tempfile, platform, re, traceback
root=Path(__file__).resolve().parent
rt=root/'runtime'
report=root/'retest-R3.txt'
report.write_text('GeoSat 1.0.14 | '+platform.system()+' '+platform.release()+' | Python '+platform.python_version()+'\n',encoding='utf8')
def log(s):
    print(s,flush=True)
    with report.open('a',encoding='utf8') as f: print(s,file=f)
# Give the parent ownership of cleanup so Windows closes all child handles first.
child="""
import contextlib,sys,traceback
from pathlib import Path
source=Path('smoke_http_112.py').read_text(encoding='utf-8')
old='with tempfile.TemporaryDirectory() as tmp:'
if source.count(old)!=1: raise RuntimeError('Unexpected R3 harness')
source=source.replace(old,'with contextlib.nullcontext(sys.argv[1]) as tmp:')
try:
    exec(compile(source,'smoke_http_112.py','exec'),dict(__name__='__main__',__file__=str(Path('smoke_http_112.py').resolve()),contextlib=contextlib))
except BaseException as exc:
    print('Failure',type(exc).__name__,getattr(exc,'winerror',None),file=sys.__stdout__)
    for frame in traceback.extract_tb(exc.__traceback__):
        print('Frame',Path(frame.filename).name,frame.lineno,file=sys.__stdout__)
    sys.exit(1)
"""
def run(name,cmd,folder):
    env=dict(os.environ,HOME=folder,LOCALAPPDATA=folder,PYTHONUTF8='1',PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',PYTHONDONTWRITEBYTECODE='1')
    log('Running '+name)
    p=subprocess.run([sys.executable,'-X','utf8','-B',*cmd],cwd=rt,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=360)
    out=p.stdout.decode('utf8','replace')
    for line in out.splitlines():
        if line.startswith(('Failure ','Frame ')):log(line)
        if line.startswith(('FAILED ','ERROR ','SKIPPED ')):log(line.split(' - ')[0].split(' External')[0][:120])
    if name=='HTTP':
        verified='PASS: local HTTP launch' in out
        log('HTTP assertions completed' if verified else 'HTTP assertions incomplete')
    else:
        verified=bool(re.search(r'\b[1-9]\d* passed',out))
        log(', '.join(re.findall(r'\d+ (?:passed|failed|skipped|warnings?|errors?)\b',out.strip().splitlines()[-1] if out.strip() else "")))
    log(name+' exit '+str(p.returncode))
    return verified and p.returncode==0
ok=True
for name in ['HTTP','Python']:
    try:
        with tempfile.TemporaryDirectory() as tmp:
            success=run(name,['-c',child,tmp] if name=='HTTP' else ['-m','pytest','-q','-rs','--tb=short','-p','no:cacheprovider'],tmp)
        log(name+' temporary profile cleanup PASS')
        ok=ok and success
    except Exception as e:
        log(name+' '+type(e).__name__+' '+str(getattr(e,'winerror',None)))
        ok=False
log('Rerun PASS (review skips and warnings)' if ok else 'Rerun incomplete or failed')
sys.exit(int(not ok))
