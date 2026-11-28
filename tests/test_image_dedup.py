import json
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / "runtime/quality-venv/bin/python"


class ImageDedupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not PYTHON.exists():
            raise unittest.SkipTest("Richiede i componenti video locali")
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        script = """from pathlib import Path
import sys,cv2,numpy as np
from PIL import Image,ImageDraw,ImageFont
p=Path(sys.argv[1]);font=ImageFont.truetype('/System/Library/Fonts/Helvetica.ttc',40)
for name,number,graphic in [('original',25,False),('number',20,False),('graphic',25,True)]:
 im=Image.new('RGB',(720,1280),'#ececf0');d=ImageDraw.Draw(im)
 d.text((60,80),'Studio: '+str(number)+' minuti',font=font,fill='black')
 d.rectangle((70,300,650,850),fill='#3f5f9f');d.ellipse((160,500,520,800),fill='#e5a577')
 if graphic:d.rectangle((530,930,610,1010),fill='#228840')
 im.save(p/(name+'.jpg'),quality=95)
 if name=='original':im.save(p/'recompressed.jpg',quality=86)
im=Image.new('RGB',(720,1280),'#ececf0');ImageDraw.Draw(im).rectangle((70,300,650,850),fill='#ae234f');im.save(p/'different.jpg')
rng=np.random.default_rng(20)
texture=rng.integers(0,256,(512,288,3),dtype=np.uint8)
texture=cv2.GaussianBlur(texture,(5,5),1)
for i in range(60):
 x,y=map(int,rng.integers([0,0],[260,480]));cv2.rectangle(texture,(x,y),(x+20,y+20),(40,180,60),2)
cv2.imwrite(str(p/'photo.jpg'),texture)
shifted=cv2.warpAffine(texture,np.float32([[1,0,1],[0,1,1]]),(288,512),borderMode=cv2.BORDER_REFLECT)
cv2.imwrite(str(p/'shifted.jpg'),shifted)
"""
        subprocess.run([PYTHON, "-c", script, cls.folder], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def frame(self, name, seconds=0, text="Studio: 25 minuti", **kwargs):
        return dict(
            file=str(self.folder / (name + ".jpg")),
            seconds=seconds,
            text=text,
            confidence=0.99,
            sharpness=10,
            **kwargs,
        )

    def dedup(self, frames, *, gallery=False):
        metadata = self.folder / "frames.json"
        metadata.write_text(json.dumps(frames))
        subprocess.run(
            [
                PYTHON,
                ROOT / "resources/dedupe_frames.py",
                metadata,
                *(["--gallery"] if gallery else []),
            ],
            check=True,
        )
        return json.loads(metadata.read_text())

    def test_same_picture_in_different_scenes_is_kept_once_at_its_real_time(self):
        one = self.frame("original", 1, scene=0)
        two = self.frame("original", 15, scene=5)
        two["file"] = str(self.folder / "recompressed.jpg")
        two["text"] = "STUDIO: 25 MINUTI!"
        two["sharpness"] = 30
        result = self.dedup([one, two])
        self.assertEqual(len(result["frames"]), 1)
        self.assertEqual(result["frames"][0]["seconds"], 15)

    def test_changed_number_is_kept_even_with_almost_identical_layout(self):
        result = self.dedup(
            [self.frame("original", 1), self.frame("number", 1.02, "Studio: 20 minuti")],
            gallery=True,
        )
        self.assertEqual(len(result["frames"]), 2)

    def test_new_graphic_is_kept_even_when_all_written_text_is_the_same(self):
        result = self.dedup([self.frame("original", 1), self.frame("graphic", 1.02)], gallery=True)
        self.assertEqual(len(result["frames"]), 2)

    def test_similar_layout_with_different_photo_is_not_a_duplicate(self):
        result = self.dedup(
            [self.frame("original", 1, ""), self.frame("different", 1.02, "")], gallery=True
        )
        self.assertEqual(len(result["frames"]), 2)

    def test_adjacent_camera_jitter_does_not_save_the_same_view_twice(self):
        result = self.dedup(
            [self.frame("photo", 1, ""), self.frame("shifted", 1.02, "")], gallery=True
        )
        self.assertEqual(len(result["frames"]), 1)

    def test_deduplication_is_idempotent_and_preserves_distinct_images(self):
        result = self.dedup(
            [
                self.frame("original", 1),
                self.frame("original", 12),
                self.frame("number", 15, "Studio: 20 minuti"),
            ]
        )
        repeated = self.dedup(result["frames"])
        self.assertEqual(result["frames"], repeated["frames"])
        self.assertEqual(len(repeated["frames"]), 2)


if __name__ == "__main__":
    unittest.main()
