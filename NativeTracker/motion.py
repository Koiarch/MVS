"""Mimic's 14-channel face and 26-channel arm packets plus local telemetry."""
from math import acos, asin, atan2, degrees, exp, hypot, isfinite
from statistics import median


def clamp(value, low=-1, high=1):
    return min(high, max(low, value))


def wrap(angle):
    return (angle + 180) % 360 - 180


def read_face(result, rich=False):
    if not result.face_blendshapes or not result.facial_transformation_matrixes:
        return None
    m = result.facial_transformation_matrixes[0]
    scores = {s.category_name: s.score for s in result.face_blendshapes[0]}
    def pair(key):
        return (scores[key+'Left'] + scores[key+'Right']) / 2
    values = [
        -degrees(atan2(m[0, 2], m[2, 2])),
        -degrees(atan2(m[1, 2], hypot(m[0, 2], m[2, 2]))),
        degrees(atan2(m[1, 0], m[0, 0])),
        scores['jawOpen'], scores['eyeBlinkLeft'], scores['eyeBlinkRight'],
        pair('mouthSmile'), scores['browInnerUp'], pair('browDown'), pair('eyeWide'),
        scores['mouthPucker'], pair('mouthFrown'),
        (scores['eyeLookOutRight'] + scores['eyeLookInLeft'] -
         scores['eyeLookOutLeft'] - scores['eyeLookInRight']) / 2,
        pair('eyeLookDown') - pair('eyeLookUp')
    ]
    if rich:
        # The transformation translates the canonical face in centimetres.
        # Positive channels move the avatar left, up, and toward the lens.
        values.extend([-float(m[0, 3]), float(m[1, 3]), float(m[2, 3]),
                       scores.get('cheekPuff', 0), scores.get('eyeSquintRight', 0),
                       scores.get('eyeSquintLeft', 0)])
    return values if all(map(isfinite, values)) else None


def coverage(points):
    return sum(0 <= p.x <= 1 and 0 <= p.y <= 1 for p in points) / len(points) if points else 0


def face_quality(result):
    """MediaPipe exposes no face detection score here. Estimate usable coverage
    from face size and how many contour, eye and mouth landmarks are in view."""
    if not result.face_landmarks or len(result.face_landmarks[0]) <= 356:
        return 0
    p = result.face_landmarks[0]
    anchors = [p[i] for i in (10, 152, 234, 356, 33, 263, 61, 291, 1)]
    if not all(isfinite(a.x) and isfinite(a.y) for a in anchors):
        return 0
    span = hypot(p[10].x - p[152].x, p[10].y - p[152].y)
    return coverage(anchors) * clamp(span / .22, 0, 1)


class Calibration:
    target = 15

    def __init__(self):
        self.samples = []
        self.center = self.last = None
        self.time = 0
        self.details = [0]*6

    @property
    def progress(self):
        return 1 if self.center is not None else len(self.samples) / self.target

    def update(self, raw, now, mirror=True):
        self.details = [0]*6
        if raw is None:
            self.samples.clear()
            self.last = None
            return None
        if self.center is None:
            if max(raw[4:6]) > .42 or raw[3] > .35:
                self.samples.clear()
                return None
            if self.samples and any(abs(wrap(raw[i]-self.samples[0][i])) > 5 for i in range(3)):
                self.samples.clear()
            self.samples.append(raw)
            if len(self.samples) < self.target:
                return None
            self.center = [wrap(raw[i]+median(wrap(x-raw[i]) for x in col)) if i < 3 else median(col)
                           for i, col in enumerate(zip(*self.samples))]
        delta = [x-y for x, y in zip(raw, self.center)]
        frame = [clamp(wrap(x), -90, 90) for x in delta[:3]]
        scales = (1.2, 1.6, 1.6, 1.45, 1.7, 1.7, 1.6, 1.2, 1.7)
        frame.extend(clamp(x*k, 0, 1) for x, k in zip(delta[3:12], scales))
        frame.extend(clamp(x*1.8) for x in delta[12:14])
        frame[4], frame[5] = frame[5], frame[4]
        if len(delta) >= 20:
            self.details = [clamp(x/span) for x, span in zip(delta[14:17], (15, 15, 25))]
            self.details.extend(clamp(x*1.5, 0, 1) for x in delta[17:20])
        if self.last and 0 < now-self.time < .25:
            weight = 1 - exp(-(now-self.time)/.055)
            for i in (0, 1, 2, 12, 13):
                frame[i] = self.last[i] + weight*(frame[i]-self.last[i])
        self.last, self.time = frame, now
        if not mirror:
            # Reflect after filtering. Toggling mirror never mixes the old and
            # new axis directions or invalidates the neutral calibration.
            frame = frame.copy()
            for i in (0, 2, 12):
                frame[i] *= -1
            frame[4], frame[5] = frame[5], frame[4]
            self.details[0] *= -1
            self.details[4], self.details[5] = self.details[5], self.details[4]
        return frame


def visible(p):
    return (p.visibility is None or p.visibility > .5) and all(map(isfinite, (p.x, p.y, p.z)))


def distance(a, b):
    return hypot(a.x-b.x, a.y-b.y, a.z-b.z)


def direction(a, b):
    length = distance(a, b)
    if length < .015:
        return None
    return [clamp(d/length) for d in (a.z-b.z, a.x-b.x, a.y-b.y)]


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def unit(v):
    length = hypot(*v)
    return [x/length for x in v] if length > .0001 else [0, 0, 0]


def bend(deg, full):
    # Small apparent bends are common even on an extended finger.
    return clamp((deg-6)/(full-6), 0, 1)


def hand_features(hand, aspect=1):
    """Return palm axes, then five groups of three flexions and signed splay.
    Use metric hand landmarks when possible. Normalized landmark z uses the
    width scale, so convert normalized y to the same units in the fallback."""
    if len(hand) != 21 or not all(map(visible, hand)):
        return None

    def axis(i, j):
        a, b = hand[i], hand[j]
        return unit((b.x-a.x, (b.y-a.y)/aspect, b.z-a.z))

    forward, across = axis(0, 9), axis(17, 5)
    along = dot(forward, across)
    across = unit([x-along*y for x, y in zip(across, forward)])
    if not any(forward) or not any(across):
        return None
    x, y, z = forward
    a, b, c = across
    normal = (y*c-z*b, z*a-x*c, x*b-y*a)

    # A direction in camera space maps to Source forward, left, up.
    values = [-z, -x, -y, -c, -a, -b]
    for base in (1, 5, 9, 13, 17):
        first, second, third = (axis(i, i+1) for i in range(base, base+3))
        if not all(map(any, (first, second, third))):
            return None
        thumb = base == 1
        # Flex out of the palm plane, independent of the spread within it.
        flex = degrees(asin(abs(clamp(dot(first, normal)))))
        mid = degrees(acos(clamp(dot(first, second))))
        tip = degrees(acos(clamp(dot(second, third))))
        # Suppress noisy sideways motion on a tightly closed fist.
        longitudinal = dot(first, forward)
        spread = degrees(atan2(dot(first, across), max(.15, longitudinal)))
        spread = ((spread-30)/45 if thumb else spread/30) * clamp(longitudinal/.4, 0, 1)
        values.extend((bend(flex, 60 if thumb else 90), bend(mid, 70 if thumb else 100),
                       bend(tip, 75), clamp(spread)))
    return values


def finger_curls(features):
    if not features:
        return [-1]*5
    return [.3*features[i]+.5*features[i+1]+.2*features[i+2] for i in range(6, 26, 4)]


def curls(hand):
    return finger_curls(hand_features(hand))


def confidence(p):
    if not all(map(isfinite, (p.x, p.y, p.z))):
        return 0
    return min([1] + [clamp(v, 0, 1) if isfinite(v) else 0
                      for v in (p.visibility, getattr(p, 'presence', None)) if v is not None])


def gap(a, b):
    return hypot(a.x-b.x, a.y-b.y)


def align_wrist(lower, elbow, wrist, aspect, weight):
    """Blend the precise 2D hand anchor into the pose forearm while retaining
    its depth. Skip end-on arms and conflicting estimates at crossed wrists."""
    dy = (elbow.x-wrist.x)*aspect
    dz = elbow.y-wrist.y
    span = hypot(dy, dz)
    scale = hypot(*lower[1:])
    if span < .045 or scale < .2 or dy*lower[1]+dz*lower[2] < .5*span*scale:
        return lower
    y = (1-weight)*lower[1] + weight*dy*scale/span
    z = (1-weight)*lower[2] + weight*dz*scale/span
    return [lower[0], *(v*scale for v in unit((y, z)))]


class ArmTracker:
    """Keep association history in camera space. Reflect only the final packets."""
    def __init__(self):
        self.wrists = [None, None]
        self.arm_at = [-1, -1]
        self.hand_at = [-1, -1]
        self.arms = [None, None]
        self.hands = [None, None]

    def match(self, points, hands, now):
        # Minimize the cost of both assignments together. A single hand cannot
        # be claimed by both arms, or stolen by whichever arm is processed first.
        options = [{None: 1.25}, {None: 1.25}]
        labels = getattr(hands, 'handedness', None) or []
        for i, hand in enumerate(hands.hand_landmarks[:2] if hands else []):
            if len(hand) != 21 or not all(map(visible, hand)):
                continue
            label = labels[i][0] if i < len(labels) and labels[i] else None
            radius = clamp(gap(hand[0], hand[9])*1.5, .09, .2)
            for slot in (0, 1):
                target = points[16-slot] if points else None
                recent = self.wrists[slot] if now-self.hand_at[slot] < .25 else None
                drift = gap(recent, hand[0]) if recent else None
                # In the raw detector frame, wrist 16 is Right and 15 is Left.
                # Reflect the assigned hands only once, at packet output.
                agrees = label and label.category_name == ('Right', 'Left')[slot]
                certainty = confidence(target) if target else 0
                distance = gap(target, hand[0]) if certainty >= .25 else None
                if distance is not None and distance <= radius:
                    cost = distance/radius
                elif certainty > .5:
                    continue
                # A partly visible elbow can make pose invent a distant wrist.
                # Retain an independently detected hand without using that
                # estimate to pull the forearm across the screen.
                elif drift is not None and drift < .13:
                    cost = .65 + drift*2
                elif agrees and label.score >= .85:
                    cost = 1.08
                else:
                    continue
                if label and not agrees:
                    cost += .34 * clamp(2*label.score-1, 0, 1)
                if drift is not None:
                    cost += min(.25, 2*drift)
                options[slot][i] = cost
        return min(((a, b) for a in options[0] for b in options[1] if a is None or a != b),
                   key=lambda pair: options[0][pair[0]] + options[1][pair[1]])

    def hand(self, slot, number, points, hands, now, aspect):
        if number is not None:
            hand = hands.hand_landmarks[number]
            world = getattr(hands, 'hand_world_landmarks', None) or []
            features = hand_features(world[number]) if number < len(world) else None
            features = features or hand_features(hand, aspect)
            if features:
                # Handedness confidence is not detection confidence. Estimate
                # usability from in-frame coverage, palm size and wrist agreement.
                quality = coverage(hand) * min(1, gap(hand[0], hand[9])/.06)
                wrist = points[16-slot] if points else None
                if wrist and confidence(wrist) >= .25 and gap(wrist, hand[0]) <= .2:
                    quality *= clamp(1-gap(wrist, hand[0])/.22, 0, 1)
                else:
                    quality *= .75
                if quality > .05:
                    self.wrists[slot] = hand[0]
                    self.hand_at[slot] = now
                    self.hands[slot] = [quality, *features]
                    return self.hands[slot]
        # Bridge a missed detection without feeding stale data back into the
        # history. Confidence decays to zero and finger control is then released.
        age = now-self.hand_at[slot]
        last = self.hands[slot]
        if last and age < .15:
            return [last[0]*(1-age/.15), *last[1:]]
        return [0]*27

    def arm(self, slot, points, world, hand, now, aspect):
        arm = None
        score = 0
        if points:
            ids = (12-slot, 14-slot, 16-slot)
            shoulder, elbow, wrist = (world[i] for i in ids)
            scores = [min(confidence(points[i]), confidence(world[i])) for i in ids]
            # A matched hand corroborates a partly obscured wrist. Never use
            # hand-relative world coordinates as a global elbow or arm position.
            paired = (self.hand_at[slot] == now and confidence(points[ids[2]]) >= .25
                      and gap(points[ids[2]], self.wrists[slot]) <= .2)
            wrist_limit = .25 if hand[0] > .5 and paired else .5
            if min(scores[:2]) > .5 and scores[2] > wrist_limit:
                upper, lower = direction(shoulder, elbow), direction(elbow, wrist)
                if upper and lower:
                    if paired:
                        weight = hand[0] * (.35 + .5*(1-scores[2]))
                        lower = align_wrist(lower, points[ids[1]], self.wrists[slot], aspect, weight)
                    other = world[11+slot]
                    lift = clamp((other.y-shoulder.y)*6) if visible(other) else 0
                    score = min(scores)
                    arm = [1, *upper, *lower, *([-1]*5), lift]
                    self.arms[slot] = arm
                    self.arm_at[slot] = now
        if not arm and now-self.arm_at[slot] < .13:
            arm = self.arms[slot]
        if not arm:
            return [0]*13, 0
        return [*arm[:7], *finger_curls(hand[1:] if hand[0] else None), arm[12]], score

    def update(self, pose, hands, now, mirror=True, aspect=1):
        world = pose.pose_world_landmarks[0] if pose and pose.pose_world_landmarks else []
        points = pose.pose_landmarks[0] if pose and pose.pose_landmarks else []
        if min(len(world), len(points)) < 17:
            points = []
        matches = self.match(points, hands, now)
        packet, detail = [], []
        stats = [0]*6
        for output, slot in enumerate((0, 1) if mirror else (1, 0)):
            hand = self.hand(slot, matches[slot], points, hands, now, aspect)
            arm, stats[output] = self.arm(slot, points, world, hand, now, aspect)
            if not mirror:
                arm[2], arm[5] = -arm[2], -arm[5]
                hand = hand.copy()
                hand[2], hand[5] = -hand[2], -hand[5]
            stats[output+2] = hand[0]
            stats[output+4] = -hand[4] * (1 if output == 0 else -1)
            packet.extend(arm)
            detail.extend(hand)
        return packet, stats, detail


def read_arms(pose, hands, mirror=True, rich=False):
    packet, stats, _ = ArmTracker().update(pose, hands, 0, mirror)
    return (packet, stats) if rich else packet
