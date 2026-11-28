import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from breviarium.tiktok_photos import TikTokPhotoError, parse_photos, photo_post_id, retrieve_photos
from resources import download_video

URL = "https://www.tiktok.com/@creator/photo/7411000000000000001/"


def entries():
    data = {
        "id": photo_post_id(URL),
        "post_type": "image",
        "imagePost": {"images": [{}, {}]},
        "author": {"uniqueId": "creator"},
        "desc": "Descrizione originale",
    }
    return [
        [2, "", data],
        [
            3,
            "https://p16.tiktokcdn-eu.com/one.jpeg",
            dict(data, num=1, type="image", extension="jpeg"),
        ],
        [
            3,
            "https://p16.tiktokcdn-eu.com/two.jpeg",
            dict(data, num=2, type="image", extension="jpeg"),
        ],
    ]


class TikTokPhotoTests(unittest.TestCase):
    def test_preserves_photo_order_creator_and_description(self):
        result = parse_photos(entries(), URL)
        self.assertEqual([i["index"] for i in result["assets"]], [1, 2])
        self.assertEqual(result["creator"], "@creator")
        self.assertEqual(result["description"], "Descrizione originale")

    def test_redirect_to_login_is_reported_instead_of_incomplete_carousel(self):
        with tempfile.TemporaryDirectory() as folder, patch("subprocess.run") as run:
            run.return_value.stdout = b"[[]]"
            run.return_value.stderr = b"error: AuthorizationError: HTTP redirect to login page"
            run.return_value.returncode = 0
            with self.assertRaises(TikTokPhotoError) as error:
                retrieve_photos(URL, folder)
            self.assertTrue(error.exception.login_required)

    def test_video_login_error_does_not_replace_saved_session(self):
        session = "# Netscape HTTP Cookie File\n.tiktok.com\tTRUE\t/\tTRUE\t0\tsessionid\tfixture\n"

        class Downloader:
            def __init__(self, options):
                self.jar = options["cookiefile"]

            def __enter__(self):
                return self

            def extract_info(self, *args, **kwargs):
                raise ValueError("TikTok is requiring login for access to this content")

            def __exit__(self, *args):
                self.jar.seek(0)
                self.jar.truncate()
                self.jar.write("Anonymous cookies")

        with tempfile.TemporaryDirectory() as folder:
            cookies = Path(folder) / "saved.txt"
            cookies.write_text(session)
            args = ["download_video.py", URL.replace("/photo/", "/video/"), folder, "ffmpeg", str(cookies)]
            with (
                patch("yt_dlp.YoutubeDL", Downloader),
                patch.object(sys, "argv", args),
                contextlib.redirect_stderr(io.StringIO()) as output,
            ):
                self.assertEqual(download_video.main(), 2)
                self.assertEqual(json.loads(output.getvalue())["code"], "tiktok_login")
            self.assertEqual(cookies.read_text(), session)

    def test_missing_images_wrong_post_and_foreign_hosts_are_rejected(self):
        with self.assertRaises(TikTokPhotoError):
            parse_photos(entries()[:-1], URL)
        wrong_id = entries()
        wrong_id[-1][-1]["id"] = "123"
        with self.assertRaises(TikTokPhotoError):
            parse_photos(wrong_id, URL)
        for target in (
            "http://p16.tiktokcdn-eu.com/two.jpeg",
            "https://tiktokcdn-eu.com.example.invalid/two.jpeg",
            "https://p16.tiktokcdn-eu.com:431/two.jpeg",
        ):
            bad_target = entries()
            bad_target[-1][1] = target
            with self.assertRaises(TikTokPhotoError):
                parse_photos(bad_target, URL)
