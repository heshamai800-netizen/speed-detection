"""Calibrated planar ground motion speed estimates (km/h)."""
from collections import deque
import math
import cv2
import numpy as np


def make_homography(points, width_m, length_m, frame_shape):
    if not isinstance(points, list) or len(points) != 4:
        raise ValueError('Click four ground points: top-left, top-right, bottom-right, bottom-left')
    w_px, h_px = frame_shape[1], frame_shape[0]
    p = np.asarray(points, dtype=np.float64)
    if p.shape != (4, 2) or not np.isfinite(p).all() or (p < 0).any() or (p > 1).any():
        raise ValueError('Calibration points must be normalized coordinates between 0 and 1')
    if not (0.5 <= float(width_m) <= 1000 and 0.5 <= float(length_m) <= 1000):
        raise ValueError('Physical calibration distances must be 0.5 to 1000 metres')
    p[:, 0] *= w_px
    p[:, 1] *= h_px
    # Reject nearly coincident / degenerate points
    if abs(cv2.contourArea(p.astype(np.float32))) < 50:
        raise ValueError('Calibration area too small or invalid')
    dest = np.asarray([[0,0],[width_m,0],[width_m,length_m],[0,length_m]], dtype=np.float32)
    H = cv2.getPerspectiveTransform(p.astype(np.float32), dest)
    if not np.isfinite(H).all() or abs(np.linalg.det(H)) < 1e-12:
        raise ValueError('Invalid calibration geometry')
    return H


def ground_xy(H, x, y):
    if H is None: return None
    vec = H @ np.array([float(x),float(y),1.0])
    if not np.isfinite(vec).all() or abs(vec[2]) < 1e-7: return None
    return (float(vec[0]/vec[2]),float(vec[1]/vec[2]))


class SpeedTracker:
    def __init__(self):
        self.history = {}
        self.smoothed = {}
        self.last_seen = {}

    def clear(self):
        self.history.clear(); self.smoothed.clear(); self.last_seen.clear()

    def update(self, track_id, position_m, timestamp):
        if position_m is None or not all(math.isfinite(v) for v in position_m): return None
        hist = self.history.setdefault(track_id, deque(maxlen=80))
        if hist and timestamp <= hist[-1][0]: return self.smoothed.get(track_id)
        if hist and timestamp - hist[-1][0] > 1.5:
            hist.clear(); self.smoothed.pop(track_id, None)
        hist.append((timestamp, tuple(position_m)))
        self.last_seen[track_id] = timestamp
        # Select a sample ~0.6s old; enough interval reduces subpixel jitter.
        older = next(((t,p) for t,p in reversed(hist) if timestamp-t >= 0.5), None)
        if older is None: return self.smoothed.get(track_id)
        dt = timestamp - older[0]
        dist = math.dist(position_m, older[1])
        speed = dist / dt * 3.6
        if speed > 180 or speed < 0: return self.smoothed.get(track_id)
        last = self.smoothed.get(track_id)
        result = speed if last is None else 0.5*speed + 0.5*last
        self.smoothed[track_id] = result
        return round(result, 1)

    def prune(self, now):
        for tid,t in list(self.last_seen.items()):
            if now-t > 3.0:
                self.history.pop(tid,None);self.smoothed.pop(tid,None);self.last_seen.pop(tid,None)
