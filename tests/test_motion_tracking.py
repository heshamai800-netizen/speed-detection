import unittest
import cv2
import numpy as np
from motion_tracking import MotionTracker

class UniversalMotionTests(unittest.TestCase):
    def test_moving_rectangle_without_yolo(self):
        tracker=MotionTracker()
        detected=[]
        for i in range(85):
            frame=np.zeros((320,480,3),dtype=np.uint8)
            if i>=22:
                x=30+(i-22)*3
                cv2.rectangle(frame,(x,135),(x+52,190),(255,255,255),-1)
            detections,_=tracker.detect(frame,i/30.,min_area=90,sensitivity=5)
            detected += [v['pixel_speed'] for v in detections if v['pixel_speed'] is not None and i>=45]
        self.assertTrue(detected)
        self.assertTrue(any(70<=v<=110 for v in detected))
    def test_pixel_scale_conversion(self):
        tracker=MotionTracker()
        speeds=[]
        for i in range(90):
            frame=np.zeros((320,480,3),dtype=np.uint8)
            if i>=22:
                x=30+(i-22)*3
                cv2.rectangle(frame,(x,135),(x+52,190),(255,255,255),-1)
            detections,_=tracker.detect(frame,i/30.,min_area=90,sensitivity=5,pixels_per_meter=90)
            speeds += [v['speed'] for v in detections if v['speed'] is not None and i>=45]
        self.assertTrue(any(3<=v<=5 for v in speeds))

if __name__=='__main__':unittest.main()
