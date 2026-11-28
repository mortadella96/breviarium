import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from breviarium.local_system import lock_archive
from breviarium.obsidian import note_filename


class WindowsCompatibilityTests(unittest.TestCase):
    def test_a_reopened_archive_lock_blocks_a_second_writer(self):
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary)
            with lock_archive(data):
                with self.assertRaises(OSError):
                    lock_archive(data)
            lock_archive(data).close()

    def test_obsidian_windows_device_names_are_valid_note_names(self):
        self.assertEqual(note_filename("CON", manual=True), "Appunto CON")
        self.assertEqual(note_filename("LPT1.intro", manual=True), "Appunto LPT1.intro")
        self.assertEqual(note_filename("Controllo Motore", manual=True), "Controllo Motore")

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Pillow non installato")
    def test_ocr_preserves_lines_and_normalizes_image_coordinates(self):
        from PIL import Image
        from resources.ocr_windows import read_frame

        data = (
            "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth"
            "\theight\tconf\ttext\n"
            "5\t1\t1\t1\t1\t1\t20\t10\t30\t10\t90.0\tCaffè\n"
            "5\t1\t1\t1\t1\t2\t60\t10\t20\t10\t80.0\tnero\n"
            "5\t1\t1\t1\t2\t1\t20\t40\t10\t10\t70.0\tAlto\n"
        )
        with tempfile.TemporaryDirectory() as temporary:
            picture = Path(temporary) / "caffè.jpg"
            Image.new("RGB", (100, 100), "white").save(picture)
            with patch("resources.ocr_windows.subprocess.check_output", return_value=data.encode()):
                record = read_frame("tesseract.exe", "ita+eng", str(picture))
        self.assertEqual(record["text"], "Caffè nero\nAlto")
        self.assertEqual(record["boxes"][0], [0.2, 0.8, 0.3, 0.1])
        self.assertAlmostEqual(record["confidence"], 0.8)
