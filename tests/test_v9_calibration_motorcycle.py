import unittest
from pathlib import Path
import numpy as np
import ast
import cv2
from speed_display import speed_label
_app_path=Path(__file__).resolve().parents[1]/'app.py'
_tree=ast.parse(_app_path.read_text(encoding='utf-8'))
_constant=next(n for n in _tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='COCO_VEHICLES' for t in n.targets))
COCO_VEHICLES=ast.literal_eval(_constant.value)
_overlay=next(n for n in _tree.body if isinstance(n,ast.FunctionDef) and n.name=='draw_calibrated_zone')
import_types={'np':np,'cv2':cv2}
exec(compile(ast.Module(body=[_overlay],type_ignores=[]),str(_app_path),'exec'),import_types)
draw_calibrated_zone=import_types['draw_calibrated_zone']

ROOT = Path(__file__).resolve().parents[1]
class V9Tests(unittest.TestCase):
    def test_scooter_and_bike_class(self):
        self.assertIn(3,COCO_VEHICLES)
        self.assertEqual(COCO_VEHICLES[3], 'Bike / Scooty')
        self.assertTrue({1,2,3,5,7}.issubset(set(COCO_VEHICLES)))
    def test_zone_modifies_visible_image(self):
        frame=np.zeros((240,400,3),dtype=np.uint8)
        p=[[.2,.25],[.7,.25],[.8,.8],[.1,.8]]
        output=draw_calibrated_zone(frame,p,4,12)
        self.assertEqual(output.shape,frame.shape)
        self.assertGreater(np.count_nonzero(output),200)
        self.assertEqual(np.count_nonzero(frame),0)
    def test_uncalibrated_zone_no_changes(self):
        frame=np.zeros((100,100,3),dtype=np.uint8)
        self.assertTrue(np.array_equal(frame,draw_calibrated_zone(frame,[],4,12)))
    def test_metric_units(self):
        self.assertEqual(speed_label(.45),'450.0 m/h')
        self.assertEqual(speed_label(1.25),'1.25 km/h')
    def test_no_pixel_speed_in_dashboard(self):
        self.assertNotIn('px/s',(ROOT/'static/app.js').read_text(encoding='utf-8'))
        self.assertNotIn('px/s',(ROOT/'templates/index.html').read_text(encoding='utf-8'))
        self.assertNotIn('id="pxPerMeter"',(ROOT/'templates/index.html').read_text(encoding='utf-8'))
if __name__ == '__main__': unittest.main()
