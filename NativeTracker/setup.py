"""Install the pinned local models. Never request a camera."""
from pathlib import Path
from hashlib import sha256
from urllib.request import urlopen
import cv2, cv2_enumerate_cameras, mediapipe

models = Path(__file__).resolve().parent / 'models'
models.mkdir(exist_ok=True)
hashes = {
    'face_landmarker': '64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff',
    'pose_landmarker_lite': '59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a',
    'hand_landmarker': 'fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1',
}
for name, expected in hashes.items():
    dest = models / (name + '.task')
    if dest.exists() and sha256(dest.read_bytes()).hexdigest() == expected:
        continue
    family = name.removesuffix('_lite')
    with urlopen(f'https://storage.googleapis.com/mediapipe-models/{family}/{name}/float16/1/{dest.name}', timeout=90) as response:
        data = response.read(32 << 20)
    if sha256(data).hexdigest() != expected:
        raise ValueError(f'Invalid model download for {name}')
    tmp = dest.with_suffix('.part')
    tmp.write_bytes(data)
    tmp.replace(dest)
print('Mimic local tracking is ready. The webcam is off.')
