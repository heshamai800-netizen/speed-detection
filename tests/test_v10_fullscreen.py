from pathlib import Path
import unittest
BASE=Path(__file__).resolve().parents[1]
class FullscreenDashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html=(BASE/'templates/index.html').read_text(encoding='utf-8')
        cls.css=(BASE/'static/style.css').read_text(encoding='utf-8')
        cls.js=(BASE/'static/app.js').read_text(encoding='utf-8')
    def test_embedded_overlay_cards(self):
        for target in ['id="cameraStage"','id="stageSpeed"','id="stageSpeedUnit"','id="stageCount"','id="stageFps"','id="stageCalibration"','id="fullscreenToggle"']:
            self.assertIn(target,self.html)
        self.assertLess(self.html.index('id="cameraStage"'), self.html.index('id="stageSpeed"'))
        self.assertLess(self.html.index('id="stageSpeed"'), self.html.index('id="cameraCover"'))
    def test_fullscreen_implemented(self):
        self.assertIn('requestFullscreen()',self.js)
        self.assertIn('exitFullscreen()',self.js)
        self.assertIn('fullscreenchange',self.js)
        self.assertIn('.camera-box:fullscreen',self.css)
    def test_live_cards_bound_to_status(self):
        for target in ["$('#stageSpeed').textContent", "$('#stageSpeedUnit').textContent", "$('#stageCount').textContent", "$('#stageFps').textContent", "$('#stageCalibration').textContent"]:
            self.assertIn(target,self.js)
    def test_camera_is_primary_section(self):
        self.assertIn('.camera-first{display:grid;grid-template-columns:minmax(0,1fr)',self.css)
        self.assertIn('class="main-grid camera-first"',self.html)
if __name__ == '__main__':unittest.main()
