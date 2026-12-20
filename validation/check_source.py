"""Verify an extracted GeoSat source package using a temporary application profile."""
from pathlib import Path
import os, sys, tempfile, subprocess, platform, hashlib, re, shutil
root = Path(__file__).resolve().parents[1]
report = root / 'validation-summary.txt'
failed = False
def record(msg):
    print(msg, flush=True)
    with report.open('a', encoding='utf8') as f:
        print(msg,file=f)
def check(label,args,cwd):
    global failed
    try:
        p=subprocess.run(args,cwd=cwd,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=300)
        summary=' '.join(re.findall(r'\d+ (?:passed|failed|skipped|warnings?|errors?)\b',p.stdout.decode(errors='replace').splitlines()[-1] if p.stdout else ''))
        ok=p.returncode==0
        record(f"{label} {'PASS' if ok else 'FAIL'} {summary}".strip())
        if not ok: print(p.stdout.decode(errors='replace')[-1500:])
    except (OSError, subprocess.TimeoutExpired) as e:
        ok=False
        record(label+' '+type(e).__name__)
    failed |= not ok
report.write_text('',encoding='utf8')
record('GeoSat 1.0.14 | '+platform.system()+' '+platform.release()+' | Python '+platform.python_version())
items=(root/'SHA256SUMS.txt').read_text().splitlines()
for line in items:
    digest,name=line.split('  ',1)
    p=root/name
    if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=digest:
        record('File mismatch '+name)
        sys.exit(1)
record(f'Package files PASS ({len(items)})')
with tempfile.TemporaryDirectory() as profile:
    env=dict(os.environ,LOCALAPPDATA=profile,HOME=profile,PYTHONDONTWRITEBYTECODE='1',PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    py=sys.executable
    rt=root/'runtime'
    check('Dependencies',[py,'-m','pip','check'],root)
    check('Self-test',[py,'app.py','--self-test'],rt)
    check('HTTP and Python rerun (see retest-R3.txt)',[py,'-X','utf8','-B','retest_r3.py'],root)
    check('Evidence',[py,'verify_evidence.py'],root)
    if shutil.which('node'):
        for f in sorted(rt.glob('test_*.js')): check(f.name,['node',f.name],rt)
    else: record('Optional Node tests SKIPPED')
record('Browser interaction is a separate test. See TESTING.md.')
sys.exit(int(failed))
