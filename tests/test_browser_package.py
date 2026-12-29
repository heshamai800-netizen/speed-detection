"""Guard against accidentally reintroducing EXE-only dependencies."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class BrowserPackagingTests(unittest.TestCase):
    def test_browser_files_exist(self):
        for name in ("app.py", "modbus_bridge.py", "RUN_WINDOWS_BROWSER.bat",
                     "requirements.txt", "templates/index.html", "static/app.js",
                     "static/style.css", "static/plc_test.js"):
            with self.subTest(name=name):
                self.assertTrue((ROOT / name).is_file())

    def test_no_embedded_exe_fallback(self):
        source = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertNotIn("_MEIPASS", source)
        self.assertNotIn("embedded_ui", source)

    def test_browser_dependencies(self):
        req = (ROOT / "requirements.txt").read_text()
        for package in ("Flask", "waitress", "pyserial", "opencv-python", "numpy"):
            self.assertIn(package.lower(), req.lower())
