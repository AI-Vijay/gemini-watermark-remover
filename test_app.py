"""Run with /usr/bin/python3 -B test_app.py from the application folder."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import numpy as np
from PIL import Image, ImageDraw
from PySide6.QtCore import Qt, QPoint, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app import ROOT, Window
from repair import Region, detect
import media


def fixture(side=48):
    array = np.full((540, 960, 4), [36, 49, 71, 255], np.uint8)
    array[:50, :, 3] = 90
    # Independent test silhouette
    shape = Image.new("L", (side * 4, side * 4), 255)
    draw = ImageDraw.Draw(shape)
    r = side * 2
    for x in (0, 2*r):
        for y in (0, 2*r):
            draw.ellipse((x-r, y-r, x+r, y+r), fill=0)
    alpha = np.array(shape.resize((side, side), Image.Resampling.LANCZOS)) / 255
    array[-side-32:-32, -side-32:-32, :3] += (alpha[:, :, None] * 72).astype("uint8")
    return array


class ProcessingTests(unittest.TestCase):
    def test_automatic(self):
        for side in (24, 48, 72):
            with self.subTest(size=side):
                frame = fixture(side)
                area = detect(frame)
                self.assertIsNotNone(area)
                self.assertLess(abs(area.x + area.w/2 - (960-32-side/2)), 3)
                self.assertLess(abs(area.y + area.h/2 - (540-32-side/2)), 3)
                clean = media.preview(frame, area)
                self.assertLess(clean[:, :, 0].max(), 48)
                self.assertIsNone(detect(clean))

    def test_export_preserves_alpha_and_existing_files(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "my photo.png"
            image = fixture()
            Image.fromarray(image).save(source)
            file_bytes = source.read_bytes()
            item, _ = media.load(source)
            region = Region(876, 456, 56, 56)
            target = media.export(item, region, directory)
            again = media.export(item, region, directory)
            self.assertNotEqual(target, again)
            self.assertEqual(source.read_bytes(), file_bytes)
            saved = np.array(Image.open(target))
            np.testing.assert_array_equal(saved[:, :, 3], image[:, :, 3])
            self.assertEqual(saved[:, :, 0].max(), 36)
            self.assertTrue(np.array_equal(image, item.frame))

    def test_edge_and_large_selection(self):
        frame = np.full((400, 600, 3), 90, np.uint8)
        frame[:180, :280] = 10
        clean = media.preview(frame, Region(0, 0, 280, 180))
        self.assertTrue(np.all(clean == 90))
        with self.assertRaises(ValueError):
            media.preview(frame, Region(0, 0, 600, 400))

    def test_video(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input clip.mp4"
            Image.fromarray(fixture()).save(path.with_suffix(".png"))
            subprocess.run(["ffmpeg", "-v", "error", "-loop", "1", "-framerate", "24",
                            "-i", str(path.with_suffix(".png")), "-f", "lavfi", "-i",
                            "sine=frequency=400", "-t", "1", "-c:v", "libx264",
                            "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)
            item, area = media.load(path)
            self.assertIsNotNone(area)
            flags = []
            with self.assertRaises(media.Cancelled):
                media.export(item, area, directory, flags.append, lambda: bool(flags))
            self.assertEqual(len(list(Path(directory).iterdir())), 2)
            output = media.export(item, area, directory)
            result, match = media.load(output)
            self.assertEqual(result.video, item.video)
            self.assertIsNone(match)
            self.assertLess(result.frame[:, :, 0].max(), 48)
            def audio(file):
                return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(file),
                                                "-map", "0:a:0", "-c", "copy", "-f", "adts", "-"])
            self.assertEqual(audio(path), audio(output))


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet((ROOT / "style.qss").read_text())

    def wait_job(self):
        until = time.monotonic()+45
        while self.window.job and time.monotonic() < until:
            self.app.processEvents()
            time.sleep(.015)
        self.assertIsNone(self.window.job)
        QTest.qWait(80)

    def setUp(self):
        self.window = Window()
        self.window.resize(1024, 660)
        self.window.show()
        QTest.qWait(80)

    def tearDown(self):
        if self.window.job:
            self.window.job.requestInterruption()
            self.window.job.wait()
            self.app.processEvents()
        self.window.close()

    def test_window(self):
        w = self.window
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "Sample photo.png"
            Image.fromarray(fixture()).save(path)
            w.open_path(path)
            self.wait_job()
            self.assertTrue(w.area and w.area.sparkle)
            w.preview.click()
            self.assertFalse(w.canvas.editable)
            w.draw.click()
            self.assertFalse(w.action.isEnabled())
            c = w.canvas
            origin = c.rect().center()
            QTest.mousePress(c, Qt.MouseButton.LeftButton, pos=origin)
            QTest.mouseRelease(c, Qt.MouseButton.LeftButton, pos=origin+QPoint(70, 35))
            self.assertFalse(w.area.sparkle)
            self.assertTrue(w.action.isEnabled())
            w.auto.click()
            self.wait_job()
            self.assertTrue(w.area.sparkle)
            w.action.click()
            self.wait_job()
            self.assertTrue(w.output.is_file())
            self.assertTrue(w.done.isVisible())

    @unittest.skipUnless("--inspect" in sys.argv or os.getenv("GEMINI_TEST_PREVIEW"), "optional screenshots")
    def test_inspect(self):
        w = self.window
        folder = Path(tempfile.mkdtemp(prefix="gemini-ui-"))
        print(f"Inspect screenshots in {folder}", flush=True)
        w.grab().save(str(folder / "landing.png"))
        def inspect_dialog():
            dialog = self.app.activeModalWidget()
            if dialog:
                dialog.grab().save(str(folder / "chooser.png"))
                dialog.reject()
        QTimer.singleShot(250, inspect_dialog)
        w.choose_btn.click()
        self.assertTrue((folder / "chooser.png").is_file())
        video = ROOT.parent / "Logo_v1.mp4"
        if not video.exists():
            return
        w.open_path(video)
        self.wait_job()
        self.assertTrue(w.area.sparkle)
        w.grab().save(str(folder / "editor.png"))
        QTest.mouseClick(w.slider, Qt.MouseButton.LeftButton, pos=w.slider.rect().center())
        QTest.qWait(230)
        self.wait_job()
        self.assertAlmostEqual(w.source.time, 2, delta=.12)
        w.resize(850, 555)
        w.slider.setValue(2200)
        QTest.qWait(240)
        self.wait_job()
        self.assertAlmostEqual(w.source.time, 2.2)
        w.preview.click()
        QTest.qWait(100)
        w.grab().save(str(folder / "preview.png"))
        with tempfile.TemporaryDirectory() as tmp:
            w.set_folder(Path(tmp))
            w.action.click()
            self.wait_job()
            self.assertTrue(w.output.is_file())
            w.grab().save(str(folder / "saved.png"))
        logo = ROOT.parent / "Replicity_logo.png"
        if logo.exists():
            w.open_path(logo)
            self.wait_job()
            w.grab().save(str(folder / "manual.png"))


if __name__ == "__main__":
    if "--inspect" in sys.argv:
        sys.argv.remove("--inspect")
    unittest.main(verbosity=2)
