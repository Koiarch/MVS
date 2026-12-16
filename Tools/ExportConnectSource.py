"""Export reviewed text files only. Never walk the game directory or upload."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import os
import re
import tempfile

root = Path(__file__).resolve().parents[1]
files = [
    'Connect/ConnectWindow.cs', 'Connect/MimicConnect.csproj', 'Connect/Program.cs',
    'Connect/Session.cs', 'Connect/Updates.cs', 'Connect/Velopack-LICENSE.txt',
    'Code/NativeCaptureWorker.cs', 'NativeTracker/worker.py', 'NativeTracker/motion.py',
    'NativeTracker/requirements.txt', 'NativeTracker/setup.py', 'Set up Webcam.cmd',
    'Tests/check_connect.py', 'Tools/BuildConnect.ps1', 'Tools/BuildInstaller.ps1',
    'Tools/sample_frames.py', 'Tools/stage_installer.py', 'Tools/ExportConnectSource.py',
    'Tools/InstallerCheck/Program.cs', 'Tools/InstallerCheck/InstallerCheck.csproj',
]
contents = {name: (root / name).read_bytes() for name in files}
docs = root / 'Connect' if (root / 'Connect/README.md').is_file() else root
contents['README.md'] = (docs / 'README.md').read_bytes()
contents['LICENSE'] = (docs / 'LICENSE').read_bytes()
contents['.gitignore'] = b"""/.check/
/.vs/
/Releases/
/NativeTracker/runtime/
/NativeTracker/models/
**/bin/
**/obj/
**/__pycache__/
*.zip
*.pfx
*.p12
*.key
.env
"""
for name, data in contents.items():
    text = data.decode('utf-8-sig')
    if re.search(r'(?i)[a-z]:[\\/]+Users[\\/]|github_pat_[a-z0-9_]{20,}|ghp_[a-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----', text):
        raise ValueError(f'Review potentially private data in {name}')
output = root / 'Mimic-Connect-Source.zip'
with tempfile.TemporaryDirectory(dir=root) as work:
    tmp = Path(work) / output.name
    with ZipFile(tmp, 'w', ZIP_DEFLATED) as archive:
        for name, data in sorted(contents.items()):
            archive.writestr(name, data)
    with ZipFile(tmp) as archive:
        assert set(archive.namelist()) == set(contents)
        assert all(archive.read(name) == data for name, data in contents.items())
    os.replace(tmp, output)
print(f'Wrote {len(contents)} files to {output}')
