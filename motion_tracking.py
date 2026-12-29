"""Universal motion tracker: relative speed, with conservative rejection of false spikes.

IMPORTANT: monocular uncalibrated video does not provide physical units. Supply
pixels_per_meter for approximate planar speed at a known subject depth.
"""
from collections import deque
import math
import cv2
import numpy as np

class MotionTracker:
    def __init__(self):
        self.background = cv2.createBackgroundSubtractorMOG2(
            history=350, varThreshold=22, detectShadows=False)
        self.prev = None
        self.prev_time = None
        self.tracks = {}
        self.next_id = 1
        self.frames = 0
        self.shape = None

    def reset(self):
        self.__init__()

    def detect(self, frame, timestamp, min_area=55, sensitivity=5, pixels_per_meter=0.):
        h, w = frame.shape[:2]
        if self.shape != (h, w):
            self.reset()
            self.shape = (h, w)
        self.frames += 1
        scale = min(1., 640. / max(w, 1))
        if scale < 1:
            scaled = cv2.resize(frame, (round(w * scale), round(h * scale)))
        else:
            scaled = frame
        gray = cv2.GaussianBlur(cv2.cvtColor(scaled, cv2.COLOR_BGR2GRAY), (5, 5), 0)
        fh, fw = gray.shape
        fg = self.background.apply(gray, learningRate=.025 if self.frames < 20 else .002)
        if self.prev is None:
            self.prev = gray
            self.prev_time = timestamp
            return [], 'Camera ready - move an object'
        dt = timestamp - self.prev_time
        if dt <= 0 or dt > .8:
            self.prev = gray
            self.prev_time = timestamp
            self.tracks.clear()
            return [], 'Camera frame timing reset'
        prev_gray = self.prev
        diff = cv2.absdiff(gray, prev_gray)
        self.prev = gray
        self.prev_time = timestamp
        sensitivity = max(1, min(5, int(sensitivity)))
        threshold = {1: 24, 2: 18, 3: 13, 4: 9, 5: 6}[sensitivity]
        temporal = (diff > threshold).astype(np.uint8) * 255
        # Background evidence helps include low-contrast object interiors while
        # temporal change ensures that stationary scene elements are ignored.
        fg = cv2.medianBlur(fg, 5)
        expanded = cv2.dilate(temporal, np.ones((9, 9), np.uint8), iterations=1)
        mask = cv2.bitwise_or(temporal, cv2.bitwise_and(fg, expanded))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        mask = cv2.dilate(mask, np.ones((5, 5), np.uint8), iterations=1)
        moving_fraction = float(np.count_nonzero(mask)) / mask.size
        if moving_fraction > .38:
            # Camera movement / exposure change affects almost entire frame.
            self.tracks.clear()
            return [], 'Global scene movement - steady camera required'
        flow = cv2.calcOpticalFlowFarneback(prev_gray, gray, None, .5, 2, 15, 2, 5, 1.1, 0)
        # Compensate for small global camera jitter (median background flow).
        common = np.median(flow.reshape(-1, 2), axis=0)
        flow_mag = cv2.magnitude(flow[:, :, 0] - common[0], flow[:, :, 1] - common[1])
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        min_scaled = max(8, float(min_area) * scale * scale)
        regions = []
        for cnt in contours:
            a = cv2.contourArea(cnt)
            if a < min_scaled or a > mask.size * .34:
                continue
            x, y, rw, rh = cv2.boundingRect(cnt)
            if rw < 4 or rh < 4:
                continue
            # Skip broad illumination/shadow stripes and thin frame artifacts.
            if rw > .85 * fw or rh > .85 * fh:
                continue
            center = ((x + rw / 2) / scale, (y + rh / 2) / scale)
            box = tuple(int(round(v / scale)) for v in (x, y, x + rw, y + rh))
            moving_flow = flow_mag[y:y+rh, x:x+rw]
            active = moving_flow[moving_flow > .3]
            flow_speed = float(np.median(active)) / (dt * scale) if active.size >= 12 else 0.
            # Unphysically large displacements are rejected, not displayed.
            if not np.isfinite(flow_speed) or flow_speed > 400.:
                flow_speed = 0.
            regions.append((center, box, a / (scale * scale), flow_speed))
        regions.sort(key=lambda item: item[2], reverse=True)
        regions = regions[:20]
        remaining = set(self.tracks)
        updated = {}
        detected = []
        # Match each candidate conservatively: do not transfer a lost ID to a
        # far-away region, which was the cause of six-figure speed spikes.
        for center, box, area, flow_speed in regions:
            selected = None
            nearest = float('inf')
            for tid in remaining:
                tr = self.tracks[tid]
                age = timestamp - tr['time']
                if not 0 < age < .35:
                    continue
                distance = math.dist(center, tr['center'])
                bw = max(box[2] - box[0], tr['box'][2] - tr['box'][0])
                bh = max(box[3] - box[1], tr['box'][3] - tr['box'][1])
                gate = min(90 * max(1., age / .033), max(24., .8 * math.hypot(bw, bh)))
                # Dissimilar box areas frequently indicate changed objects.
                if area / max(tr['area'], 1) > 4 or tr['area'] / max(area, 1) > 4:
                    continue
                if distance <= gate and distance < nearest:
                    selected, nearest = tid, distance
            if selected is None:
                tid = self.next_id
                self.next_id += 1
                history = deque(maxlen=7)
                instant = flow_speed
                hits = 1
            else:
                tid = selected
                remaining.remove(tid)
                prior = self.tracks[tid]
                history = prior['history']
                elapsed = timestamp - prior['time']
                center_speed = nearest / elapsed if elapsed > .001 else 0.
                instant = .65 * center_speed + .35 * flow_speed if center_speed > 0 else flow_speed
                # Reject implausible association jumps and high-frequency noise.
                if instant > max(400., .6 * math.hypot(w, h)):
                    history.clear()
                    instant = 0.
                hits = prior['hits'] + 1
                history.append(instant)
            speed = float(np.median(list(history))) if history else 0.
            # New tracks need two observations to measure displacement.
            updated[tid] = {'center': center, 'box': box, 'area': area,
                            'time': timestamp, 'history': history, 'hits': hits}
            ppm = float(pixels_per_meter)
            kmh = speed * 3.6 / ppm if ppm > 0 and hits > 1 else None
            detected.append({'id': tid, 'type': 'Moving region', 'speed': kmh,
                             'pixel_speed': round(speed, 1), 'box': box,
                             'center': center, 'overspeed': False})
        # Keep tracks briefly through an occlusion without displaying ghost boxes.
        for tid in remaining:
            prior = self.tracks[tid]
            if timestamp - prior['time'] < .20:
                updated[tid] = prior
        self.tracks = updated
        return detected, None
