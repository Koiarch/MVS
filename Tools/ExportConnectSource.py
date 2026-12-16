"""Export reviewed text files only. Never walk the game directory or upload."""
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import argparse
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
    'Tools/CheckConnectRelease.py',
    'Tools/InstallerCheck/Program.cs', 'Tools/InstallerCheck/InstallerCheck.csproj',
]
ignore = b"""/.check/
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
.env.*
*.user
*.suo
*.snk
*.pem
"""

private = re.compile(
    r'(?i)[a-z]:[\\/]+Users[\\/]|/(?:Users|home)/[^/\s]+/|github_pat_[a-z0-9_]{20,}|'
    r'gh[pousr]_[a-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|'
    r'https?://[^/\s:@]+:[^/\s@]+@|(?:AKIA|ASIA)[A-Z0-9]{16}\b'
)


def check_source(contents):
    if set(contents) != set(files) | {'README.md', 'LICENSE', '.gitignore'}:
        raise ValueError('Unexpected source archive inventory')
    for name, data in contents.items():
        text = data.decode('utf-8-sig')
        if not text.strip() or '\0' in text or private.search(text):
            raise ValueError(f'Review empty, binary or potentially private data in {name}')
    if b'MIT License' not in contents['LICENSE'] or b'Copyright' not in contents['LICENSE']:
        raise ValueError('Missing Mimic Connect MIT notice')


def reviewed_sources():
    def read(path):
        if path.is_symlink() or path.resolve() != path or not path.is_file():
            raise ValueError(f'Expected a regular source file: {path.name}')
        return path.read_bytes()

    docs = root / 'Connect' if (root / 'Connect/README.md').is_file() else root
    contents = {name: read(root / name) for name in files}
    contents['README.md'] = read(docs / 'README.md')
    contents['LICENSE'] = read(docs / 'LICENSE')
    contents['.gitignore'] = ignore
    check_source(contents)
    return contents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Write a new source ZIP without replacing an existing file')
    args = parser.parse_args()
    output = args.output or root / 'Mimic-Connect-Source.zip'
    contents = reviewed_sources()
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        tmp = Path(work) / output.name
        with ZipFile(tmp, 'w') as archive:
            for name, data in sorted(contents.items()):
                # Fixed timestamps make repeat exports of a checkout byte-identical.
                archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
        with ZipFile(tmp) as archive:
            if archive.namelist() != sorted(contents) or any(archive.read(n) != d for n, d in contents.items()):
                raise ValueError('Source ZIP verification failed')
        if args.output:
            os.link(tmp, output)
        else:
            os.replace(tmp, output)
    print(f'Wrote {len(contents)} files to {output}')


if __name__ == '__main__':
    main()
