import subprocess
import sys
import zipfile
from pathlib import Path


def test_backup_creates_archive(tmp_path):
    root = Path(__file__).resolve().parent.parent
    result = subprocess.run(
        [sys.executable, str(root / 'scripts' / 'backup.py'), '--output', str(tmp_path), '--skip-chroma'],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    archives = list(tmp_path.glob('gena-backup-*.zip'))
    assert len(archives) == 1
    with zipfile.ZipFile(archives[0]) as zf:
        names = zf.namelist()
        assert 'manifest.json' in names
        assert 'data/tg_taxonomy.json' in names
