import unittest
import cv2
import numpy as np
from motion_tracking import MotionTracker
from speed_display import display_speed, speed_label

class SpeedDisplayTests(unittest.TestCase):
    def test_below_one_kmh_is_mphour(self):
        self.assertEqual(display_speed(0.25),(250.0,'m/h'))
        self.assertEqual(speed_label(0.999),'999.0 m/h')
        self.assertEqual(display_speed(0.0004),(0.4,'m/h'))
    def test_at_one_kmh_is_kmh(self):
        self.assertEqual(display_speed(1.0),(1.0,'km/h'))
        self.assertEqual(speed_label(5.53),'5.53 km/h')
    def test_uncalibrated(self):
        self.assertEqual(display_speed(None),(None,None))
    def test_motion_has_nonzero_sub_one(self):
        tracker=MotionTracker(); values=[]
        for i in range(80):
            frame=np.zeros((320,480,3),dtype=np.uint8)
            if i>=22:
                x=30+(i-22)
                cv2.rectangle(frame,(x,135),(x+40,190),(255,255,255),-1)
            items,_=tracker.detect(frame,i/30.,min_area=55,sensitivity=5,pixels_per_meter=300)
            values.extend(o['speed'] for o in items if o['speed'] is not None and i>=45)
        self.assertTrue(any(0<s<1 for s in values),values)
        self.assertTrue(any(display_speed(s)[1]=='m/h' for s in values if s is not None))

if __name__=='__main__':unittest.main()
