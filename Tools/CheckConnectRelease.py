"""Verify a local Connect release without installing, launching or uploading it."""
import argparse
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
import sys
from xml.etree import ElementTree
from zipfile import ZipFile, BadZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ExportConnectSource import reviewed_sources, check_source, root

PORTABLE = 'Mimic-Connect-win-x64.zip'
SOURCE = 'Mimic-Connect-Source.zip'
INSTALLER = 'Mimic-Connect-Setup.exe'
FEED = 'releases.win.json'
SUMS = 'SHA256SUMS.txt'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def stable(version):
    require(re.fullmatch(r'(0|[1-9][0-9]{0,4})(\.(0|[1-9][0-9]{0,4})){2}', version or '')
            and version != '0.0.0' and max(map(int, version.split('.'))) <= 65534,
            'Expected a nonzero stable three-part version with components up to 65534')
    return version


def digest(path, algorithm='sha256'):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def inventory(archive):
    names = set()
    for entry in archive.infolist():
        name = entry.filename
        path = PureWindowsPath(name)
        key = name.casefold()
        require(key not in names and not path.anchor and name and ':' not in name
                and path.as_posix() == name.rstrip('/') and '..' not in path.parts
                and not any(part.endswith((' ', '.')) for part in path.parts)
                and not entry.flag_bits & 1 and (entry.external_attr >> 16) & 0o170000 != 0o120000,
                f'Unsafe or duplicate path in {archive.filename}: {name}')
        names.add(key)
        require(not {'.git', '.vs', '.check', '__pycache__', 'runtime', 'obj', 'bin'} & set(key.split('/'))
                and not path.name.lower().startswith('.env')
                and not key.endswith(('.key', '.pfx', '.p12', '.snk', '.pdb', '.log', '.user', '.pyc',
                                      '.dmp', '.suo', '.env', '.bak', 'direct_url.json'))
                and (not key.endswith('.pem') or key.endswith('/site-packages/certifi/cacert.pem')),
                f'Unexpected private or build file: {name}')


def app(path, version, sources, installed=False):
    prefix = 'lib/app/' if installed else ''
    with ZipFile(path) as archive:
        inventory(archive)
        if installed:
            meta = ElementTree.fromstring(archive.read('MimicConnect.nuspec')).find('{*}metadata')
            for name, value in {'id': 'MimicConnect', 'version': version, 'rid': 'win-x64',
                                'mainExe': 'MimicConnect.exe'}.items():
                require(meta is not None and meta.findtext('{*}' + name) == value, f'Wrong package {name}')
        licenses = {'Notices/Mimic-Connect-LICENSE.txt': sources['LICENSE']}
        if installed:
            licenses['Notices/Velopack-LICENSE.txt'] = sources['Connect/Velopack-LICENSE.txt']
        for name, expected in licenses.items():
            require(archive.read(prefix + name) == expected, f'Mismatched notice: {name}')
        for name in ('MimicConnect.exe', 'MimicConnect.dll', 'Notices/Components.txt',
                     'Notices/dotnet-LICENSE.txt', 'Notices/dotnet-ThirdPartyNotices.txt',
                     'NativeTracker/python/python.exe', 'NativeTracker/python/LICENSE.txt',
                     'Preview/Studio.png', 'Preview/Speech.png'):
            require(archive.getinfo(prefix + name).file_size > 0, f'Empty file: {name}')
        for name in ('NativeTracker/motion.py', 'NativeTracker/worker.py', 'NativeTracker/requirements.txt'):
            require(archive.read(prefix + name) == sources[name], f'Stale tracker: {name}')
        deps = json.loads(archive.read(prefix + 'MimicConnect.deps.json'))['libraries']
        require(f'MimicConnect/{version}' in deps, f'{path.name} was not built for {version}')
        require(any(key.startswith('Velopack/') for key in deps) == installed, 'Wrong updater configuration')
        pins = dict(re.findall(r"'([a-z_]+)': '([0-9a-f]{64})'", sources['NativeTracker/setup.py'].decode()))
        for model in ('face_landmarker', 'hand_landmarker', 'pose_landmarker_lite'):
            with archive.open(prefix + 'NativeTracker/models/' + model + '.task') as stream:
                require(hashlib.file_digest(stream, 'sha256').hexdigest() == pins.get(model), f'Bad model: {model}')


def release(folder, version, write_checksums, match_source):
    package = f'MimicConnect-{version}-full.nupkg'
    outputs = [INSTALLER, FEED, package, PORTABLE, SOURCE]
    expected = set(outputs if write_checksums else outputs + [SUMS])
    require({entry.name for entry in folder.iterdir()} == expected, 'Missing or extra release files')
    for name in expected:
        path = folder / name
        require(path.is_file() and not path.is_symlink() and path.stat().st_size, f'Invalid file: {name}')
    hashes = {name: digest(folder / name) for name in outputs}
    sums = ''.join(f'{value}  {name}\n' for name, value in hashes.items())
    if not write_checksums:
        require((folder / SUMS).read_text('ascii') == sums, f'{SUMS} mismatch')
    with (folder / INSTALLER).open('rb') as stream:
        require(stream.read(2) == b'MZ', 'Installer is not a Windows executable')
    assets = json.loads((folder / FEED).read_bytes())['Assets']
    require(len(assets) == 1, 'Expected one full package in the feed')
    for key, value in {'PackageId': 'MimicConnect', 'Type': 'Full', 'Version': version,
                       'FileName': package, 'Size': (folder / package).stat().st_size,
                       'SHA256': hashes[package].upper(), 'SHA1': digest(folder / package, 'sha1').upper()}.items():
        require(assets[0][key] == value, f'Feed {key} mismatch')
    with ZipFile(folder / SOURCE) as source:
        inventory(source)
        require(sum(item.file_size for item in source.infolist()) < 8 * 1024 * 1024, 'Oversized source archive')
        contents = {name: source.read(name) for name in source.namelist()}
        check_source(contents)
        if match_source:
            require(contents == reviewed_sources(), 'Source changed during build')
    app(folder / PORTABLE, version, contents)
    app(folder / package, version, contents, installed=True)
    if write_checksums:
        require(folder.resolve().is_relative_to(root / '.check'), 'Only write checksums inside .check')
        with (folder / SUMS).open('x', encoding='ascii', newline='\n') as stream:
            stream.write(sums)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, nargs='?', help='Releases/<version>')
    parser.add_argument('--version', help='Expected version, defaults to directory name')
    parser.add_argument('--portable', type=Path, help='Verify a portable ZIP against the checkout')
    parser.add_argument('--write-checksums', action='store_true', help='Only for new, isolated staging directories')
    parser.add_argument('--match-source', action='store_true', help='Require exact checkout contents')
    args = parser.parse_args()
    if args.portable and not (args.directory or args.write_checksums):
        version = stable(args.version)
        app(args.portable, version, reviewed_sources())
    elif args.directory and not args.portable:
        version = stable(args.version or args.directory.name)
        release(args.directory, version, args.write_checksums, args.match_source)
    else:
        parser.error('Supply one release directory or --portable ZIP --version x.y.z')
    print(f'Checked Mimic Connect {version}: {args.portable or args.directory}')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, BadZipFile, ElementTree.ParseError) as exc:
        sys.exit(f'Connect validation failed: {exc}')
