import unittest
from speed_math import make_homography,ground_xy,SpeedTracker

class MathTests(unittest.TestCase):
    def test_calibration(self):
        H=make_homography([[.1,.1],[.9,.1],[.9,.9],[.1,.9]],4,12,(1000,1000,3))
        self.assertAlmostEqual(ground_xy(H,100,100)[0],0,places=3)
        self.assertAlmostEqual(ground_xy(H,900,900)[1],12,places=3)
    def test_known_speed(self):
        s=SpeedTracker()
        self.assertIsNone(s.update(1,(0,0),0))
        self.assertAlmostEqual(s.update(1,(0,5),.5),36,places=1)
    def test_uncalibrated(self):
        self.assertIsNone(SpeedTracker().update(1,None,1))
    def test_bad_points(self):
        with self.assertRaises(ValueError):make_homography([[0,0],[0,0],[0,0],[0,0]],4,12,(1000,1000,3))

if __name__=='__main__':unittest.main()
