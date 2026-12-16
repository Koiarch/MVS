"""Private MediaPipe worker. Only --capture may scan or open a camera."""
import argparse
import base64
from collections import deque
from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path
from queue import SimpleQueue
import sys
from threading import Event, Thread
from time import monotonic, sleep

from motion import ArmTracker, Calibration, face_quality, read_face, visible

ROOT = Path(__file__).resolve().parent
os.environ.setdefault('MPLCONFIGDIR', str(ROOT / 'runtime' / 'mpl'))
commands = SimpleQueue()
confirmed = Event()
# Maximum input width, face FPS cap, body FPS cap, preview FPS cap.
PROFILES = ((480, 20, 10, 6), (640, 30, 16, 8), (960, 30, 24, 10))


def controls():
    try:
        for line in sys.stdin:
            try:
                code = int(line)
                if code == 610:
                    confirmed.set()
                else:
                    commands.put(code)
            except ValueError:
                continue
    finally:
        # Parent closed the pipe. Release even if a driver is blocked in read().
        os._exit(0)


def send(line):
    print(line, flush=True)


def packet(values, prefix=''):
    send(prefix + json.dumps([round(float(x), 4) for x in values], allow_nan=False, separators=(',', ':')))


def arguments(argv):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--capture', action='store_true')
    source.add_argument('--test-avatar', action='store_true')
    parser.add_argument('--await-start', action='store_true')
    parser.add_argument('--remember-calibration', action='store_true')
    return parser.parse_args(argv)


if __name__ == '__main__':
    args = arguments(sys.argv[1:])
    send('native:boot')


import cv2
import mediapipe as mp
from mediapipe.tasks.python import vision


def device_key(camera):
    # DirectShow indexes shift when devices are unplugged. Prefer the stable
    # moniker path. Never transfer selection to the next available camera.
    if camera.path:
        return ('path', camera.path.casefold())
    return ('name', camera.name, camera.vid, camera.pid, camera.index)


class CameraProfile:
    """Per-user neutral values outside Velopack's replaceable app directory."""
    def __init__(self, directory):
        self.path = directory / 'calibration-v1.json'
        self.centers = {}
        self.preferred = None
        try:
            if self.path.stat().st_size > 65536:
                return
            data = json.loads(self.path.read_text(encoding='utf-8'))
            for key, values in data['centers'].items():
                if (len(key) == 64 and all(c in '0123456789abcdef' for c in key)
                        and isinstance(values, list) and len(values) == 20
                        and all(type(v) in (int, float) and isfinite(v) and abs(v) <= 1000 for v in values)):
                    self.centers[key] = values
            if data.get('selected') in self.centers:
                self.preferred = data['selected']
        except (OSError, ValueError, TypeError, OverflowError, KeyError, AttributeError, RecursionError):
            pass  # A new or damaged profile must never stop tracking.

    @staticmethod
    def fingerprint(key):
        return sha256(json.dumps(key, separators=(',', ':')).encode()).hexdigest()

    def save(self, key, center):
        if not key or center is None or len(center) != 20:
            return
        token = self.fingerprint(key)
        self.centers.pop(token, None)
        self.centers[token] = [round(float(x), 6) for x in center]
        self.preferred = token
        while len(self.centers) > 16:
            del self.centers[next(iter(self.centers))]
        temp = self.path.with_suffix(f'.{os.getpid()}.tmp')
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp.write_text(json.dumps({'selected': token, 'centers': self.centers},
                                       allow_nan=False), encoding='utf-8')
            temp.replace(self.path)
        except (OSError, ValueError):
            pass  # Keep this session usable even on read-only profiles.


class Camera:
    """Retry a missing/busy source without changing the selected device."""
    def __init__(self, scan, open_device, preferred=None):
        self.scan, self.open_device = scan, open_device
        self.preferred = preferred
        self.cap = self.selected = None
        self.devices = []
        self.scan_at = self.retry_at = self.epoch = 0
        self.state = 'missing'

    def close(self):
        if self.cap is not None:
            try:
                self.cap.release()
            except (OSError, RuntimeError, cv2.error):
                pass
            self.cap = None

    def select(self, key):
        self.close()
        self.selected = key
        self.retry_at = self.scan_at = 0

    def names(self):
        return [('• ' if device_key(d) == self.selected else '') + (d.name or 'Camera')[:50]
                for d in self.devices]

    def read(self, now, width, preview):
        if now >= self.scan_at and (self.cap is None or preview):
            self.scan_at = now + 3
            try:
                self.devices = list(self.scan())[:32]
                if self.cap is not None and not any(device_key(d) == self.selected for d in self.devices):
                    self.close()
            except (OSError, RuntimeError, cv2.error):
                if self.cap is None:
                    self.devices = []
            if self.selected is None and self.devices:
                if self.preferred:
                    self.selected = next((device_key(d) for d in self.devices
                                          if CameraProfile.fingerprint(device_key(d)) == self.preferred), None)
                else:
                    self.selected = device_key(self.devices[0])
        if self.cap is None and now < self.retry_at:
            return None
        try:
            if self.cap is None:
                found = next((d for d in self.devices if device_key(d) == self.selected), None)
                if found is None:
                    self.state = 'missing'
                    self.scan_at = self.retry_at = now + 1
                    return None
                self.cap = self.open_device(found.index, cv2.CAP_DSHOW)
                if self.cap.isOpened():
                    self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
                    self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, width*3//4)
                    self.cap.set(cv2.CAP_PROP_FPS, 30)
                    self.epoch += 1
            if self.cap.isOpened():
                ok, frame = self.cap.read()
                if ok and frame is not None and frame.size:
                    return frame
        except (OSError, RuntimeError, cv2.error):
            pass
        self.close()
        self.state = 'unavailable'
        self.scan_at = self.retry_at = now + 1
        return None


def model(name):
    return mp.tasks.BaseOptions(model_asset_path=str(ROOT / 'models' / (name+'.task')))


class Detector:
    def __init__(self):
        self.face = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=model('face_landmarker'), running_mode=vision.RunningMode.VIDEO,
            output_face_blendshapes=True, output_facial_transformation_matrixes=True))
        self.pose = self.hands = None
        self.last_stamp = 0
        self.reset()

    def reset_body(self):
        self.body_at = 0
        self.arm_tracker = ArmTracker()
        self.pose_result = self.hand_result = None
        self.arm_stats = [0]*6

    def reset(self):
        self.reset_body()
        self.face_result = None
        self.face_score = 0
        self.calibration = Calibration()
        self.timings = deque()

    def process(self, frame, mode, mirror, width, body_fps):
        if mode and not self.pose:
            self.pose = vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(
                base_options=model('pose_landmarker_lite'), running_mode=vision.RunningMode.VIDEO))
        if mode == 2 and not self.hands:
            self.hands = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
                base_options=model('hand_landmarker'), running_mode=vision.RunningMode.VIDEO, num_hands=2))
        now = monotonic()
        stamp = self.last_stamp = max(int(now*1000), self.last_stamp+1)
        if frame.shape[1] > width:
            frame = cv2.resize(frame, (width, round(frame.shape[0]*width/frame.shape[1])),
                               interpolation=cv2.INTER_AREA)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        self.face_result = self.face.detect_for_video(image, stamp)
        raw = read_face(self.face_result, rich=True)
        self.face_score = face_quality(self.face_result) if raw else 0
        motion = self.calibration.update(raw, now, mirror)
        body = fingers = None
        if mode and now >= self.body_at:
            # Keep the fractional cadence. Resetting from "now" on every pass
            # would turn 24 body samples/s into 15 on a 30 FPS camera.
            step = 1/body_fps
            self.body_at = (now if now-self.body_at >= step else self.body_at) + step
            self.pose_result = self.pose.detect_for_video(image, stamp)
            self.hand_result = self.hands.detect_for_video(image, stamp) if mode == 2 else None
            body, self.arm_stats, fingers = self.arm_tracker.update(
                self.pose_result, self.hand_result, now, mirror, frame.shape[1]/frame.shape[0])
        end = monotonic()
        # Processing time includes conversion, inference and feature extraction,
        # not model startup, driver waits, preview encoding or pipe backpressure.
        self.timings.append((end, (end-now)*1000))
        while self.timings[0][0] < end-1:
            self.timings.popleft()
        if motion:
            packet(motion)
        if body is not None:
            packet(body)
            if mode == 2:
                packet(fingers, 'hands:')
        return 'live' if motion else ('center' if raw else 'searching')

    def stats(self):
        n = len(self.timings)
        elapsed = self.timings[-1][0]-self.timings[0][0] if n > 1 else 0
        fps = (n-1)/elapsed if elapsed else 0
        ms = sum(t[1] for t in self.timings)/n if n else 0
        return [fps, ms, self.calibration.progress, self.face_score, *self.arm_stats[:4],
                *self.calibration.details, *self.arm_stats[4:]]

    def preview(self, frame, mirror, face, body):
        small = cv2.resize(frame, (192, 144), interpolation=cv2.INTER_AREA)

        def draw(points, edges, color):
            def pixel(p):
                return (round(p.x*191), round(p.y*143))
            for a, b in edges:
                if max(a, b) < len(points) and visible(points[a]) and visible(points[b]):
                    cv2.line(small, pixel(points[a]), pixel(points[b]), color, 1, cv2.LINE_AA)

        if face and self.face_result.face_landmarks:
            edges = vision.FaceLandmarksConnections.FACE_LANDMARKS_CONTOURS
            draw(self.face_result.face_landmarks[0], ((e.start, e.end) for e in edges), (255, 213, 142))
        if body and self.pose_result and self.pose_result.pose_landmarks:
            draw(self.pose_result.pose_landmarks[0], ((11, 12), (11, 13), (13, 15),
                                                      (12, 14), (14, 16)), (174, 255, 87))
        if body and self.hand_result:
            for hand in self.hand_result.hand_landmarks:
                edges = vision.HandLandmarksConnections.HAND_CONNECTIONS
                draw(hand, ((e.start, e.end) for e in edges), (74, 201, 255))
        if mirror:
            small = cv2.flip(small, 1)
        return cv2.cvtColor(small, cv2.COLOR_BGR2RGBA)

    def close(self):
        for task in (self.hands, self.pose, self.face):
            if task:
                task.close()


def test_frame(name):
    image = cv2.imread(str(ROOT.parent / 'Preview' / name))
    if image is None:
        raise ValueError('Missing test fixture')
    return image[60:, 470:1070].copy()


def main(options):
    cv2.setNumThreads(1)
    camera = profile = None
    save_center = False
    if options.capture:
        if options.remember_calibration and os.environ.get('LOCALAPPDATA'):
            profile = CameraProfile(Path(os.environ['LOCALAPPDATA']) / 'Koiarch' / 'MimicConnect')
        camera = Camera(lambda: enumerate_cameras(cv2.CAP_DSHOW), cv2.VideoCapture,
                        profile.preferred if profile else None)
    elif options.test_avatar:
        still, speech = test_frame('Studio.png'), test_frame('Speech.png')
    else:
        raise ValueError('A source flag is required')
    detector = Detector()
    preview = face_overlay = body_overlay = False
    mirror = True
    mode, quality = 0, 1
    epoch = announce_at = preview_at = stats_at = 0
    advertised = []
    status = ''
    try:
        while True:
            start = monotonic()
            while not commands.empty():
                code = commands.get()
                if code in (400, 401):
                    preview = code == 401
                    announce_at = preview_at = 0
                    if camera and preview:
                        camera.scan_at = 0
                elif 500 <= code < 500+len(advertised) and camera and preview:
                    # Resolve against the exact list displayed by the editor.
                    camera.select(advertised[code-500])
                    announce_at = 0
                elif code == 611:
                    detector.reset()
                    save_center = True
                    announce_at = stats_at = 0
                elif 612 <= code <= 614:
                    if mode == 2 and code != 614:
                        packet([0]*54, 'hands:')
                    mode = code-612
                    detector.reset_body()
                    if not mode:
                        packet([0]*26)
                elif code in (620, 621):
                    mirror = code == 621
                    detector.reset_body()
                    stats_at = preview_at = 0
                elif code in (622, 623):
                    face_overlay = code == 623
                elif code in (624, 625):
                    body_overlay = code == 625
                elif 626 <= code <= 628 and quality != code-626:
                    quality = code-626
                    if camera and camera.cap is not None:
                        camera.select(camera.selected)
                    detector.reset_body()
                    detector.timings.clear()

            width, fps, body_fps, preview_fps = PROFILES[quality]
            if camera:
                frame = camera.read(start, width, preview)
                if epoch != camera.epoch:
                    epoch = camera.epoch
                    detector.reset()
                    if profile and camera.selected:
                        token = profile.fingerprint(camera.selected)
                        detector.calibration.center = profile.centers.get(token)
                        save_center = detector.calibration.center is None or profile.preferred != token
                    announce_at = stats_at = 0
            else:
                frame = speech if detector.calibration.center and int(start*2) % 2 else still
            if frame is None:
                state = camera.state
                if state != status:
                    detector.reset()
                    stats_at = 0
                    if mode:
                        packet([0]*26)
                    if mode == 2:
                        packet([0]*54, 'hands:')
            else:
                state = detector.process(frame, mode, mirror, width, body_fps)
                if profile and save_center and detector.calibration.center is not None:
                    profile.save(camera.selected, detector.calibration.center)
                    save_center = False
                if preview and start >= preview_at:
                    preview_at = start + 1/preview_fps
                    rgba = detector.preview(frame, mirror, face_overlay, body_overlay)
                    send('preview:' + base64.b64encode(rgba).decode('ascii'))
            if start >= stats_at:
                stats_at = start + .125
                packet(detector.stats(), 'stats:')
            if state != status or start >= announce_at:
                status, announce_at = state, start+1
                if preview:
                    if camera:
                        advertised = [device_key(d) for d in camera.devices]
                    names = camera.names() if camera else ['• Test frame']
                    send('devices:' + json.dumps(names))
                send('native:' + status)
            sleep(max(0, (1/fps if frame is not None else .1) - (monotonic()-start)))
    finally:
        if camera:
            camera.close()
        detector.close()


if __name__ == '__main__':
    # Windows native extension imports can block on the CRT lock held by a
    # concurrent stdin read. Load them before starting the EOF watchdog.
    if args.capture:
        from cv2_enumerate_cameras import enumerate_cameras
    Thread(target=controls, daemon=True).start()
    if args.await_start and not confirmed.wait(15):
        os._exit(0)
    main(args)
