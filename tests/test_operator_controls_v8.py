import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

class OperatorControlsTests(unittest.TestCase):
    def test_html_has_live_controls(self):
        page=(ROOT/'templates/index.html').read_text(encoding='utf-8')
        for key in ['id="quickAll"','id="quickVehicles"','id="quickBoxes"','id="showBoxes"','id="stream"','id="source"']:
            self.assertIn(key,page)
    def test_js_has_mode_and_overlay_calls(self):
        code=(ROOT/'static/app.js').read_text(encoding='utf-8')
        self.assertIn("quickMode('universal')",code)
        self.assertIn("quickMode('vehicles')",code)
        self.assertIn('show_boxes:enabled',code)
    def test_overlay_only_gates_rectangles(self):
        code=(ROOT/'app.py').read_text(encoding='utf-8')
        self.assertGreaterEqual(code.count("if frame_options.get('show_boxes',True)"),2)
        self.assertIn("'show_boxes':True",code)
        self.assertIn("new['show_boxes']",code)

if __name__=='__main__':unittest.main()
