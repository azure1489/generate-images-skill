import unittest

import conftest_path  # pyright: ignore[reportUnusedImport]
import generate_image  # pyright: ignore[reportUnusedImport]


class SmokeImport(unittest.TestCase):
    def test_module_imports(self):
        self.assertTrue(hasattr(generate_image, "main"))


class SniffImageMime(unittest.TestCase):
    def test_png(self):
        self.assertEqual(generate_image._sniff_image_mime(b"\x89PNG\r\n\x1a\nrest"), "image/png")

    def test_jpeg(self):
        self.assertEqual(generate_image._sniff_image_mime(b"\xff\xd8\xff\xe0rest"), "image/jpeg")

    def test_gif87(self):
        self.assertEqual(generate_image._sniff_image_mime(b"GIF87arest"), "image/gif")

    def test_gif89(self):
        self.assertEqual(generate_image._sniff_image_mime(b"GIF89arest"), "image/gif")

    def test_webp(self):
        self.assertEqual(
            generate_image._sniff_image_mime(b"RIFF\x00\x00\x00\x00WEBPVP8 "),
            "image/webp",
        )

    def test_unknown_returns_none(self):
        self.assertIsNone(generate_image._sniff_image_mime(b"not-an-image-header"))

    def test_too_short(self):
        self.assertIsNone(generate_image._sniff_image_mime(b"\x89P"))


if __name__ == "__main__":
    unittest.main()
