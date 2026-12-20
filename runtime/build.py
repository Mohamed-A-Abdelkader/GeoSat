"""Cross-build a standalone Windows x64 launcher with a bundled GIS runtime."""
import hashlib,os,shutil,subprocess,sys,tempfile,urllib.request,zipfile
from pathlib import Path
root=Path(__file__).resolve().parent
os.chdir(root)
with tempfile.TemporaryDirectory() as tmp:
    base=Path(tmp);runtime=base/'runtime'
    py=base/'python.zip'
    urllib.request.urlretrieve('https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip',py)
    if hashlib.sha256(py.read_bytes()).hexdigest()!='4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3':
        raise RuntimeError('Python download checksum mismatch')
    with zipfile.ZipFile(py) as z:z.extractall(runtime)
    subprocess.check_call([sys.executable,'-m','pip','install','--target',str(runtime),'--platform','win_amd64','--python-version','312','--only-binary=:all:','--no-compile','-r','requirements.txt'])
    shutil.copytree('ui',runtime/'ui')
    # Keep every first-party module imported by the desktop app in the
    # standalone Windows runtime. The older short list omitted the USGS,
    # Hyperion, Copernicus, jobs and preflight adapters.
    first_party = (
        'app.py','core.py','quality.py','multi.py','edition.py','verify.py',
        'preflight.py','usgs.py','cdse.py','jobs.py','hyperspectral.py',
        'hyper_review.py','hyperion.py','hyperion_coverage.py','spectral_quality.py','recovery.py','safety113.py',
        'test_landsat_full_inspection.py','GO-LICENSE'
    )
    for name in first_party:
        if Path(name).is_file(): shutil.copy(name,runtime)
    with zipfile.ZipFile('runtime.zip','w',8,compresslevel=3) as z:
        for f in runtime.rglob('*'):
            if f.is_file() and '__pycache__' not in f.parts and f.suffix!='.whl':z.write(f,f.relative_to(runtime))
    subprocess.check_call(['go','build','-trimpath','-ldflags=-H windowsgui -s -w','-o','GeoSat.exe','launcher.go'],env=dict(os.environ,GOOS='windows',GOARCH='amd64',CGO_ENABLED='0'))
