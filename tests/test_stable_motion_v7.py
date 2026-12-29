import unittest
import numpy as np
import cv2
from motion_tracking import MotionTracker

class StableMotionV7(unittest.TestCase):
    def test_no_motion_no_ghost_speed(self):
        tracker=MotionTracker()
        f=np.zeros((240,320,3),np.uint8)
        for n in range(25):
            got,_=tracker.detect(f,n/30.)
        self.assertEqual(got,[])

    def test_jump_does_not_generate_huge_speed(self):
        tracker=MotionTracker()
        vals=[]
        for n in range(45):
            frame=np.zeros((240,320,3),np.uint8)
            if n>6:
                x=20+(n-7)*2
                if n==27:x=260
                cv2.rectangle(frame,(min(x,275),100),(min(x,275)+35,145),(250,250,250),-1)
            got,_=tracker.detect(frame,n/30.,min_area=30)
            vals.extend(v['pixel_speed'] for v in got)
        self.assertTrue(vals)
        self.assertLessEqual(max(vals),400)

if __name__=='__main__': unittest.main()
