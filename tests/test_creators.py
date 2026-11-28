import unittest
from breviarium.creators import creator_from_metadata


class CreatorTests(unittest.TestCase):
    def test_public_username_wins_over_numeric_id_and_nickname(self):
        self.assertEqual(
            creator_from_metadata(
                {
                    "uploader": "actual.name_",
                    "uploader_id": "7521943257589580855",
                    "creator": "A different display name",
                }
            ),
            "@actual.name_",
        )

    def test_numeric_id_and_display_name_are_not_used_as_usernames(self):
        self.assertEqual(
            creator_from_metadata(
                {"uploader_id": "7521943257589580855", "creator": "Cool Creator"}
            ),
            "",
        )
        self.assertEqual(
            creator_from_metadata(
                {
                    "uploader_id": "7521943257589580855",
                    "uploader_url": "https://www.tiktok.com/@7521943257589580855",
                }
            ),
            "",
        )

    def test_readable_profile_url_recovers_handle_but_opaque_id_does_not(self):
        self.assertEqual(
            creator_from_metadata({"uploader_url": "https://www.tiktok.com/@real_creator"}),
            "@real_creator",
        )
        self.assertEqual(
            creator_from_metadata(
                {"uploader_url": "https://www.tiktok.com/@MS4wLjABAAAAopaquesecret"}
            ),
            "",
        )
        self.assertEqual(creator_from_metadata({"webpage_url": "https://other.example/@wrong"}), "")

    def test_a_handle_in_the_video_url_does_not_override_missing_author_metadata(self):
        self.assertEqual(
            creator_from_metadata({"webpage_url": "https://www.tiktok.com/@old_name/video/123"}), ""
        )

    def test_explicit_uploader_with_numeric_username_is_preserved(self):
        self.assertEqual(
            creator_from_metadata({"uploader": "123456", "uploader_id": "99999999"}), "@123456"
        )


if __name__ == "__main__":
    unittest.main()
