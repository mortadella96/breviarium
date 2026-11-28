import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from breviarium.quality import compact_sources, describe_fast_frames, merge_fast_parts, tidy_result


class FastVisualTests(unittest.TestCase):
    def test_repeated_screen_text_is_deduplicated_without_dropping_spoken_content(self):
        sources = [
            {"id": "a0", "kind": "audio", "seconds": 0, "text": "Parole pronunciate."},
            {
                "id": "v0",
                "kind": "visual",
                "seconds": 0,
                "text": "unused",
                "literal_text": "Titolo\nPrimo dettaglio",
                "description_text": "Una foto.",
            },
            {
                "id": "v1",
                "kind": "visual",
                "seconds": 1,
                "text": "unused",
                "literal_text": "Titolo\nSecondo dettaglio",
                "description_text": "Una foto.",
            },
        ]
        compact = compact_sources(sources)
        self.assertEqual(compact[0], sources[0])
        self.assertIn("Secondo dettaglio", compact[2]["text"])
        self.assertEqual(sum(s["text"].count("Titolo") for s in compact), 2)
        self.assertEqual(sum(s["text"].count("Una foto.") for s in compact), 1)

    def test_visual_model_reads_bounded_groups_not_every_motion_frame(self):
        calls = []

        class Model:
            def chat(self, prompt, schema, **kwargs):
                calls.append(kwargs["images"])
                return {
                    "frames": [
                        {"id": str(i), "kind": "scene", "description": name, "unclear": False}
                        for i, name in enumerate(kwargs["images"])
                    ]
                }

        frames = [
            {
                "file": f"{i}.jpg",
                "seconds": i * 0.1,
                "scene": i // 5,
                "sharpness": i,
                "text": "Scritta",
            }
            for i in range(20)
        ]
        details = describe_fast_frames(Model(), frames, threading.Event(), lambda *args: None)
        self.assertEqual(len(calls), 1)
        self.assertTrue(all(len(c) == 4 for c in calls))
        self.assertEqual(set(details), {"4.jpg", "9.jpg", "14.jpg", "19.jpg"})
        self.assertEqual(details["4.jpg"]["description"], "4.jpg")

    def test_merging_and_deduplication_preserve_every_audited_fact(self):
        claim = lambda text, source: {"text": text, "sources": [source]}
        one = {
            "title": "Video",
            "summary": [claim("Fatto uno", "a0"), claim("Fatto due", "a0")],
            "points": [claim("Dettaglio uno", "a0")],
            "lists": [],
            "topics": ["Studio"],
            "warnings": [],
        }
        two = {
            "title": "Video",
            "summary": [claim("Fatto tre", "a1"), claim("Fatto quattro", "a1")],
            "points": [claim("Dettaglio uno", "v0")],
            "lists": [],
            "topics": ["studio"],
            "warnings": [],
        }
        result = merge_fast_parts([one, two])
        tidy_result(result)
        self.assertEqual(len(result["summary"]), 2)
        facts = {c["text"] for c in result["summary"] + result["points"]}
        self.assertEqual(
            facts, {"Fatto uno", "Fatto due", "Fatto tre", "Fatto quattro", "Dettaglio uno"}
        )
        detail = next(c for c in result["points"] if c["text"] == "Dettaglio uno")
        self.assertEqual(detail["sources"], ["a0", "v0"])
        self.assertEqual(result["topics"], ["Studio"])

    def test_image_batches_shrink_if_the_model_cannot_handle_the_group(self):
        from breviarium.media import ProcessingError

        sizes = []

        class Model:
            def release(self):
                pass

            def chat(self, prompt, schema, **kwargs):
                images = kwargs["images"]
                sizes.append(len(images))
                if len(images) > 2:
                    raise ProcessingError("temporary memory pressure")
                return {
                    "frames": [
                        {"id": str(i), "kind": "photo", "description": name, "unclear": False}
                        for i, name in enumerate(images)
                    ]
                }

        frames = [
            {"file": str(i), "seconds": i, "scene": i, "sharpness": 1, "text": ""} for i in range(4)
        ]
        details = describe_fast_frames(Model(), frames, threading.Event(), lambda *args: None)
        self.assertEqual(sizes, [4, 2, 2])
        self.assertEqual(set(details), {"0", "1", "2", "3"})

    def test_a_graphic_outside_the_text_is_never_classified_as_text_only(self):
        root = Path(__file__).resolve().parents[1]
        python = root / "runtime/quality-venv/bin/python"
        vision = root / "runtime/vision"
        if not python.exists() or not vision.exists():
            self.skipTest("Richiede i componenti locali")
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            code = """from PIL import Image,ImageDraw,ImageFont
import sys
from pathlib import Path
p=Path(sys.argv[1]);font=ImageFont.truetype('/System/Library/Fonts/Helvetica.ttc',22)
for name,graphic in [('text',False),('graphic',True)]:
 im=Image.new('RGB',(600,450),'white');d=ImageDraw.Draw(im)
 d.text((30,30),'A clear heading about a study session',font=font,fill='black')
 d.text((30,90),'Study for 25 minutes then take a break',font=font,fill='black')
 if graphic:d.rectangle((140,180,460,400),fill='blue')
 im.save(p/(name+'.png'))
"""
            subprocess.run([python, "-c", code, str(temp)], check=True)
            output = subprocess.check_output(
                [vision, str(temp / "text.png"), str(temp / "graphic.png")]
            )
            records = json.loads(output)
            path = temp / "frames.json"
            path.write_text(json.dumps(records))
            subprocess.run([python, root / "resources/classify_frames.py", path], check=True)
            classified = json.loads(path.read_text())
            self.assertTrue(classified[0]["text_only"])
            self.assertFalse(classified[1]["text_only"])


if __name__ == "__main__":
    unittest.main()
