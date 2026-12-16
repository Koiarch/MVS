"""Stage only tracking data and dependencies from a locally built portable ZIP."""
from pathlib import Path, PurePosixPath
from zipfile import ZipFile
import shutil
import sys

from PIL import Image, ImageDraw

archive, stage = map(Path, sys.argv[1:])
root = archive.parent
with ZipFile(archive) as source:
    for entry in source.infolist():
        parts = PurePosixPath(entry.filename).parts
        if not parts or parts[0] not in ('NativeTracker', 'Preview', 'Notices'):
            continue
        target = stage.joinpath(*parts).resolve()
        if not target.is_relative_to(stage.resolve()) or ':' in entry.filename or '\\' in entry.filename:
            raise ValueError(entry.filename)
        if entry.is_dir():
            continue
        target.parent.mkdir(exist_ok=True, parents=True)
        with source.open(entry) as data, target.open('xb') as out:
            shutil.copyfileobj(data, out)
for relative in ('NativeTracker/worker.py', 'NativeTracker/motion.py', 'NativeTracker/requirements.txt',
                 'NativeTracker/models/face_landmarker.task',
                 'NativeTracker/models/hand_landmarker.task', 'NativeTracker/models/pose_landmarker_lite.task'):
    if (root/relative).read_bytes() != (stage/relative).read_bytes():
        raise ValueError(f'Stale {relative} in the ZIP. Rebuild with BuildConnect.ps1 -Replace.')
for relative in ('NativeTracker/python/python.exe', 'Notices/Components.txt', 'Preview/Studio.png', 'Preview/Speech.png'):
    if not (stage/relative).is_file():
        raise FileNotFoundError(relative)

# Recreate the existing tray mark as a multi-resolution Windows shell icon.
icon = Image.new('RGBA', (512, 512))
draw = ImageDraw.Draw(icon)
draw.ellipse((8, 8, 503, 503), fill='#7ef2cf')
for x, height in ((144, 162), (256, 320), (368, 206)):
    draw.rounded_rectangle((x-33, 256-height//2, x+33, 256+height//2), 31, fill='#11151f')
icon.save(stage.parent/'Mimic.ico', sizes=[(n,n) for n in (16,24,32,48,64,128,256)])
