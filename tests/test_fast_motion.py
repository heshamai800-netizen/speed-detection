import unittest
import numpy as np
import cv2
from motion_tracking import MotionTracker

class FastMotionTests(unittest.TestCase):
    def test_hand_sized_object(self):
        t=MotionTracker(); got=[]
        for i in range(45):
            f=np.zeros((360,640,3),dtype=np.uint8)
            if i>=7:
                x=40+(i-7)*8
                cv2.circle(f,(x,170),15,(210,210,210),-1)
            out,_=t.detect(f,i/30,min_area=30,sensitivity=5)
            got.extend([o['pixel_speed'] for o in out if o['pixel_speed'] is not None])
        self.assertTrue(got,'Fast small-object motion missing')
        self.assertGreater(max(got),40)
    def test_stationary_scene(self):
        t=MotionTracker();f=np.zeros((240,320,3),dtype=np.uint8)
        results=[t.detect(f,i/30,min_area=30,sensitivity=5)[0] for i in range(25)]
        self.assertFalse(any(results))
if __name__=='__main__':unittest.main()
