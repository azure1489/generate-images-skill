import base64
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import conftest_path  # pyright: ignore[reportUnusedImport]
import generate_image  # pyright: ignore[reportUnusedImport]


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16  # minimal sniffable PNG-ish bytes


class SmokeImport(unittest.TestCase):
    def test_module_imports(self):
        self.assertTrue(hasattr(generate_image, "main"))


class LooksLikeSize(unittest.TestCase):
    def test_valid_square(self):
        self.assertTrue(generate_image._looks_like_size("1024x1024"))

    def test_valid_landscape_arbitrary(self):
        self.assertTrue(generate_image._looks_like_size("2048x768"))

    def test_missing_separator(self):
        self.assertFalse(generate_image._looks_like_size("1024"))

    def test_negative_rejected(self):
        self.assertFalse(generate_image._looks_like_size("-1024x768"))

    def test_zero_rejected(self):
        self.assertFalse(generate_image._looks_like_size("0x512"))

    def test_non_numeric(self):
        self.assertFalse(generate_image._looks_like_size("largex768"))

    def test_extra_segment(self):
        self.assertFalse(generate_image._looks_like_size("1024x768x1"))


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


class ResolveInputImageLocal(unittest.TestCase):
    def test_local_png_path(self):
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            f.write(PNG_BYTES)
            path = f.name
        try:
            raw, mime, filename = generate_image._resolve_input_image(path)
            self.assertEqual(raw, PNG_BYTES)
            self.assertEqual(mime, "image/png")
            self.assertEqual(filename, Path(path).name)
        finally:
            Path(path).unlink()

    def test_local_heic_falls_back_to_suffix(self):
        with tempfile.NamedTemporaryFile(suffix=".heic", delete=False) as f:
            f.write(b"\x00\x00\x00\x20ftypheic")  # not in sniff table
            path = f.name
        try:
            _, mime, _ = generate_image._resolve_input_image(path)
            self.assertEqual(mime, "image/heic")
        finally:
            Path(path).unlink()

    def test_local_unknown_format_errors(self):
        with tempfile.NamedTemporaryFile(suffix=".xyz", delete=False) as f:
            f.write(b"garbage")
            path = f.name
        try:
            with self.assertRaises(generate_image.ImageGenError) as ctx:
                generate_image._resolve_input_image(path)
            self.assertIn("unsupported image type", str(ctx.exception))
        finally:
            Path(path).unlink()

    def test_local_missing_path_errors(self):
        with self.assertRaises(generate_image.ImageGenError):
            generate_image._resolve_input_image("/nonexistent/path/to/nowhere.png")


class ResolveInputImageDataUrl(unittest.TestCase):
    def test_data_url_png(self):
        payload = base64.b64encode(PNG_BYTES).decode("ascii")
        spec = f"data:image/png;base64,{payload}"
        raw, mime, filename = generate_image._resolve_input_image(spec)
        self.assertEqual(raw, PNG_BYTES)
        self.assertEqual(mime, "image/png")
        self.assertEqual(filename, "inline.png")

    def test_data_url_without_base64_errors(self):
        with self.assertRaises(generate_image.ImageGenError):
            generate_image._resolve_input_image("data:image/png,raw-bytes")

    def test_data_url_non_image_errors(self):
        with self.assertRaises(generate_image.ImageGenError):
            generate_image._resolve_input_image("data:text/plain;base64,aGVsbG8=")

    def test_data_url_unknown_subtype_filename(self):
        payload = base64.b64encode(PNG_BYTES).decode("ascii")
        spec = f"data:image/weirdformat;base64,{payload}"
        _, mime, filename = generate_image._resolve_input_image(spec)
        self.assertEqual(mime, "image/weirdformat")
        self.assertEqual(filename, "inline.bin")

    def test_data_url_rejects_base64_substring_false_positive(self):
        with self.assertRaises(generate_image.ImageGenError):
            generate_image._resolve_input_image("data:image/png;base64-strict,iVBOR")

    def test_data_url_rejects_malformed_base64(self):
        with self.assertRaises(generate_image.ImageGenError):
            generate_image._resolve_input_image("data:image/png;base64,!!!not-valid-b64!!!")

    def test_data_url_accepts_extra_params_before_base64(self):
        payload = base64.b64encode(PNG_BYTES).decode("ascii")
        spec = f"data:image/png;charset=utf-8;base64,{payload}"
        raw, mime, _ = generate_image._resolve_input_image(spec)
        self.assertEqual(raw, PNG_BYTES)
        self.assertEqual(mime, "image/png")


class _FakeHttpResponse:
    def __init__(self, body: bytes, content_type: str = ""):
        self._body = body
        self.headers = {"Content-Type": content_type}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._body


class ResolveInputImageHttp(unittest.TestCase):
    def test_http_url_uses_content_type(self):
        with mock.patch.object(
            generate_image, "urlopen",
            return_value=_FakeHttpResponse(b"\xff\xd8\xff\xe0raw", content_type="image/jpeg"),
        ):
            raw, mime, filename = generate_image._resolve_input_image("https://example.com/foo.jpg")
        self.assertEqual(raw, b"\xff\xd8\xff\xe0raw")
        self.assertEqual(mime, "image/jpeg")
        self.assertEqual(filename, "foo.jpg")

    def test_http_url_falls_back_to_sniff_when_content_type_missing(self):
        with mock.patch.object(
            generate_image, "urlopen",
            return_value=_FakeHttpResponse(PNG_BYTES, content_type=""),
        ):
            _, mime, _ = generate_image._resolve_input_image("https://example.com/x.png")
        self.assertEqual(mime, "image/png")

    def test_http_url_with_empty_path_uses_remote_fallback_filename(self):
        with mock.patch.object(
            generate_image, "urlopen",
            return_value=_FakeHttpResponse(PNG_BYTES, content_type="image/png"),
        ):
            _, _, filename = generate_image._resolve_input_image("https://example.com/")
        self.assertEqual(filename, "remote.png")

    def test_http_url_unknown_mime_errors(self):
        with mock.patch.object(
            generate_image, "urlopen",
            return_value=_FakeHttpResponse(b"garbage", content_type="application/octet-stream"),
        ):
            with self.assertRaises(generate_image.ImageGenError):
                generate_image._resolve_input_image("https://example.com/x.bin")


class BuildMultipartBody(unittest.TestCase):
    def test_fields_and_files_present(self):
        body, boundary = generate_image._build_multipart_body(
            fields={"prompt": "hello", "n": "1"},
            files=[("image", "a.png", b"\x89PNGdata", "image/png")],
        )
        self.assertTrue(boundary.startswith("----generate-images-skill-"))
        text = body.decode("latin-1")  # safe for inspection
        self.assertIn(f"--{boundary}\r\n", text)
        self.assertIn('Content-Disposition: form-data; name="prompt"\r\n\r\nhello\r\n', text)
        self.assertIn('Content-Disposition: form-data; name="n"\r\n\r\n1\r\n', text)
        self.assertIn(
            'Content-Disposition: form-data; name="image"; filename="a.png"\r\n'
            'Content-Type: image/png\r\n\r\n',
            text,
        )
        self.assertIn("\x89PNGdata\r\n", text)
        self.assertTrue(text.endswith(f"--{boundary}--\r\n"))

    def test_multiple_image_parts_use_same_field_name(self):
        body, boundary = generate_image._build_multipart_body(
            fields={"prompt": "x"},
            files=[
                ("image", "a.png", b"AAAA", "image/png"),
                ("image", "b.jpg", b"BBBB", "image/jpeg"),
            ],
        )
        text = body.decode("latin-1")
        self.assertEqual(text.count('name="image"'), 2)
        self.assertIn('filename="a.png"', text)
        self.assertIn('filename="b.jpg"', text)
        self.assertIn("AAAA", text)
        self.assertIn("BBBB", text)

    def test_binary_safe(self):
        binary = bytes(range(256))
        body, boundary = generate_image._build_multipart_body(
            fields={},
            files=[("image", "x.bin", binary, "application/octet-stream")],
        )
        # The body must contain the raw 256 distinct bytes uninterrupted.
        marker = b'\r\n\r\n' + binary + b'\r\n'
        self.assertIn(marker, body)


if __name__ == "__main__":
    unittest.main()
