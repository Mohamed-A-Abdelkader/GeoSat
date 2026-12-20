"""Run archived V16 recovery checks without modifying the evidence."""
from pathlib import Path
import subprocess
import sys
import tempfile
import csv
root = Path(__file__).resolve().parent
def run(script, *args):
    subprocess.run([sys.executable, root / 'reproducibility' / script, *args], cwd=root, check=True)
def rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.reader(stream))
with tempfile.TemporaryDirectory() as folder:
    pairs, masks = (Path(folder) / name for name in ('pairs.csv', 'masks.csv'))
    run('reanalyse_recovery.py', 'reproducibility/synthetic/recovery_comparison.csv',
        'reproducibility/synthetic/coverage_validation.csv', pairs)
    run('verify_archived_masks.py', 'reproducibility/synthetic/masks', masks)
    for actual, ref in [(pairs, 'tables/TableS17_Recovery_paired_outcomes.csv'),
                        (masks, 'reproducibility/Synthetic_mask_independent_recheck.csv')]:
        if rows(actual) != rows(root / ref):
            raise SystemExit('Mismatch in ' + ref)
        print('CSV match', ref)
    run('verify_real_masks.py')
