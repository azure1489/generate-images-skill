# Image-to-Image Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend `generate_image.py` so the same script handles both text-to-image (current) and reference-image editing via a new repeatable `--input-image` flag, across both `images` and `responses` API modes.

**Architecture:** Add a small input-resolution layer (`_sniff_image_mime`, `_resolve_input_image`) and a stdlib multipart writer (`_build_multipart_body` + `_request_multipart`). Branch `main()` to call new `_edit_images_endpoint` / `_edit_responses_endpoint` only when `--input-image` is supplied; otherwise the existing functions run unchanged. Stdlib-only, no third-party dependencies.

**Tech Stack:** Python 3 stdlib (`urllib`, `base64`, `unittest`, `uuid`, `pathlib`). OpenAI-compatible HTTP APIs: `/v1/images/edits` (multipart) and `/v1/responses` (SSE).

**Spec reference:** `docs/superpowers/specs/2026-05-28-image-to-image-design.md`

---

## File Structure

**Modify:**
- `generate-images/scripts/generate_image.py` — all script changes happen here, in a few focused additions.
- `generate-images/SKILL.md` — new "Image-to-Image" section + one-line workflow update.
- `README.md` — Features bullet + Usage examples.

**Create:**
- `tests/test_generate_image.py` — stdlib `unittest` tests for the new pure helpers (sniffer, data-URL parser, local-file resolver, multipart writer). The repo currently has no test suite; this seeds a minimal one. Tests touch only pure functions — no network, no API key.
- `tests/conftest_path.py` — tiny helper that prepends `generate-images/scripts/` to `sys.path` so the test file can `import generate_image`. (We do this in a file rather than inline-in-test to avoid duplicating the path hack if more tests are added later.)

**Out of scope:** No new files in `generate-images/` itself (keeps the shippable skill directory lean).

---

## Task 1: Add test scaffolding

**Files:**
- Create: `tests/conftest_path.py`
- Create: `tests/test_generate_image.py` (initial skeleton, no real tests yet)

- [ ] **Step 1: Create the path helper**

Create `tests/conftest_path.py`:

```python
"""Prepend the skill's scripts/ directory to sys.path so tests can import generate_image."""
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent.parent / "generate-images" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
```

- [ ] **Step 2: Create the test file skeleton**

Create `tests/test_generate_image.py`:

```python
import unittest

import conftest_path  # noqa: F401  (side-effect: adds scripts/ to sys.path)
import generate_image  # noqa: F401  (smoke-import only for now)


class SmokeImport(unittest.TestCase):
    def test_module_imports(self):
        self.assertTrue(hasattr(generate_image, "main"))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 3: Run the smoke test**

Run from project root:
```bash
python -m unittest tests.test_generate_image -v
```
Expected: `test_module_imports ... ok` and `OK`.

- [ ] **Step 4: Commit**

```bash
git add tests/conftest_path.py tests/test_generate_image.py
git commit -m "test: scaffold stdlib unittest harness for generate_image"
```

---

## Task 2: `_sniff_image_mime` byte-header sniffer

**Files:**
- Modify: `generate-images/scripts/generate_image.py` (add new function near top, after `SIZES`)
- Modify: `tests/test_generate_image.py` (add test class)

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_generate_image.py` after the `SmokeImport` class:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```bash
python -m unittest tests.test_generate_image.SniffImageMime -v
```
Expected: 7 errors, all `AttributeError: module 'generate_image' has no attribute '_sniff_image_mime'`.

- [ ] **Step 3: Implement `_sniff_image_mime`**

In `generate-images/scripts/generate_image.py`, after the `SIZES` constant block (around line 41), add:

```python
def _sniff_image_mime(data: bytes) -> Optional[str]:
    """Return image MIME from magic bytes, or None if unknown."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data[0:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None
```

(Earlier draft had a single `if len(data) < 12: return None` guard at the top — that's wrong: it falsely returns None for valid JPEG/GIF inputs in the test set. Only WEBP needs the length check.)

- [ ] **Step 4: Run tests to verify they pass**

Run:
```bash
python -m unittest tests.test_generate_image.SniffImageMime -v
```
Expected: 7 tests, `OK`.

- [ ] **Step 5: Commit**

```bash
git add generate-images/scripts/generate_image.py tests/test_generate_image.py
git commit -m "feat: add _sniff_image_mime byte-header detector"
```

---

## Task 3: `_resolve_input_image` — local + data: URL paths

**Files:**
- Modify: `generate-images/scripts/generate_image.py` (add helper after `_sniff_image_mime`)
- Modify: `tests/test_generate_image.py` (add test class)

This task handles two of the three sources. HTTP(S) is deferred to Task 4 so this stays bite-sized.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_generate_image.py`:

```python
import base64
import tempfile
from pathlib import Path


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16  # minimal sniffable PNG-ish bytes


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
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
python -m unittest tests.test_generate_image.ResolveInputImageLocal tests.test_generate_image.ResolveInputImageDataUrl -v
```
Expected: all errors with `AttributeError: module 'generate_image' has no attribute '_resolve_input_image'`.

- [ ] **Step 3: Implement `_resolve_input_image` (local + data: only)**

In `generate-images/scripts/generate_image.py`, after `_sniff_image_mime`, add:

```python
_SUFFIX_MIME_FALLBACK = {
    ".heic": "image/heic",
    ".heif": "image/heic",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}

_MIME_FILENAME_EXT = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
    "image/heic": "heic",
    "image/bmp": "bmp",
    "image/tiff": "tiff",
}


def _resolve_input_image(spec: str) -> Tuple[bytes, str, str]:
    """Return (raw_bytes, mime, filename) for one --input-image spec.

    Sources: local file path, http(s) URL, or data: URL. Raises ImageGenError on failure.
    """
    if spec.startswith("data:"):
        return _resolve_data_url(spec)
    if spec.startswith("http://") or spec.startswith("https://"):
        return _resolve_http_url(spec)
    return _resolve_local_path(spec)


def _resolve_data_url(spec: str) -> Tuple[bytes, str, str]:
    head, _, payload = spec[len("data:"):].partition(",")
    if not payload:
        raise ImageGenError("invalid data: URL (no payload)")
    if ";base64" not in head:
        raise ImageGenError("invalid data: URL (only ;base64 is supported)")
    mime = head.split(";", 1)[0].strip() or "application/octet-stream"
    if not mime.startswith("image/"):
        raise ImageGenError(f"data: URL is not an image (mime={mime})")
    try:
        raw = base64.b64decode(payload, validate=False)
    except Exception as exc:
        raise ImageGenError(f"data: URL base64 decode failed: {exc}") from exc
    ext = _MIME_FILENAME_EXT.get(mime, "bin")
    return raw, mime, f"inline.{ext}"


def _resolve_local_path(spec: str) -> Tuple[bytes, str, str]:
    path = Path(spec).expanduser()
    if not path.is_file():
        raise ImageGenError(f"input image not found: {spec}")
    raw = path.read_bytes()
    mime = _sniff_image_mime(raw) or _SUFFIX_MIME_FALLBACK.get(path.suffix.lower())
    if not mime:
        raise ImageGenError(f"unsupported image type: {spec}")
    return raw, mime, path.name
```

Note: `_resolve_http_url` is referenced but not yet defined. We'll add it in Task 4. For now, add a temporary stub at the bottom of the file (above `_parse_args`):

```python
def _resolve_http_url(spec: str) -> Tuple[bytes, str, str]:
    raise ImageGenError("http(s) input images not yet implemented")
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
python -m unittest tests.test_generate_image -v
```
Expected: all tests `OK` (smoke + sniff + local + data url).

- [ ] **Step 5: Commit**

```bash
git add generate-images/scripts/generate_image.py tests/test_generate_image.py
git commit -m "feat: add _resolve_input_image for local files and data: URLs"
```

---

## Task 4: `_resolve_input_image` — HTTP(S) source

**Files:**
- Modify: `generate-images/scripts/generate_image.py` (replace stub `_resolve_http_url`)
- Modify: `tests/test_generate_image.py` (add test class)

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_generate_image.py`:

```python
from unittest import mock
import io


class _FakeHttpResponse:
    def __init__(self, body: bytes, content_type: str = "image/png"):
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
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
python -m unittest tests.test_generate_image.ResolveInputImageHttp -v
```
Expected: 4 failures with `ImageGenError: http(s) input images not yet implemented`.

- [ ] **Step 3: Replace `_resolve_http_url` stub with real implementation**

In `generate-images/scripts/generate_image.py`, replace the stub at the bottom with this implementation (best placed right after `_resolve_local_path`):

```python
def _resolve_http_url(spec: str) -> Tuple[bytes, str, str]:
    req = Request(spec, headers={"User-Agent": "generate-images-skill"})
    try:
        with urlopen(req, timeout=60) as resp:
            raw = resp.read()
            ct = (resp.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
    except HTTPError as exc:
        raise ImageGenError(f"failed to fetch input image ({exc.code}): {spec}") from exc
    except URLError as exc:
        raise ImageGenError(f"failed to fetch input image: {exc}") from exc

    mime = ct if ct.startswith("image/") else None
    if not mime:
        mime = _sniff_image_mime(raw)
    if not mime:
        raise ImageGenError(f"unsupported image type from URL: {spec}")

    path_basename = Path(urlsplit(spec).path).name
    if not path_basename:
        ext = _MIME_FILENAME_EXT.get(mime, "bin")
        filename = f"remote.{ext}"
    else:
        filename = path_basename
    return raw, mime, filename
```

Delete the stub `_resolve_http_url` that raised `NotImplementedError`-equivalent.

- [ ] **Step 4: Run tests to verify they pass**

```bash
python -m unittest tests.test_generate_image -v
```
Expected: all tests `OK` (smoke + sniff + local + data url + http).

- [ ] **Step 5: Commit**

```bash
git add generate-images/scripts/generate_image.py tests/test_generate_image.py
git commit -m "feat: add HTTP(S) source support to _resolve_input_image"
```

---

## Task 5: `_build_multipart_body` writer

**Files:**
- Modify: `generate-images/scripts/generate_image.py` (add helper near top, after `_resolve_*`)
- Modify: `tests/test_generate_image.py` (add test class)

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_generate_image.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
python -m unittest tests.test_generate_image.BuildMultipartBody -v
```
Expected: errors with `AttributeError: module 'generate_image' has no attribute '_build_multipart_body'`.

- [ ] **Step 3: Implement `_build_multipart_body`**

In `generate-images/scripts/generate_image.py`, add after the `_resolve_*` helpers:

```python
def _build_multipart_body(
    fields: Dict[str, str],
    files: list,  # list of (name, filename, raw_bytes, mime)
) -> Tuple[bytes, str]:
    boundary = "----generate-images-skill-" + uuid.uuid4().hex
    sep = f"--{boundary}\r\n".encode("utf-8")
    chunks: list = []
    for k, v in fields.items():
        chunks.append(sep)
        chunks.append(
            f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode("utf-8")
        )
        chunks.append(str(v).encode("utf-8"))
        chunks.append(b"\r\n")
    for name, filename, raw, mime in files:
        chunks.append(sep)
        chunks.append(
            f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
            f'Content-Type: {mime}\r\n\r\n'.encode("utf-8")
        )
        chunks.append(raw)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), boundary
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
python -m unittest tests.test_generate_image -v
```
Expected: all `OK`.

- [ ] **Step 5: Commit**

```bash
git add generate-images/scripts/generate_image.py tests/test_generate_image.py
git commit -m "feat: add stdlib multipart/form-data body writer"
```

---

## Task 6: `_request_multipart` HTTP helper

**Files:**
- Modify: `generate-images/scripts/generate_image.py` (add helper alongside `_request_json`)

No unit tests — this is a thin wrapper over `urlopen`. It will be exercised by Task 7's manual smoke test.

- [ ] **Step 1: Add `_request_multipart`**

In `generate-images/scripts/generate_image.py`, after `_request_json` (around line 99), add:

```python
def _request_multipart(
    url: str,
    *,
    api_key: str,
    body: bytes,
    boundary: str,
    timeout: int = 300,
) -> Tuple[int, str, Dict[str, str]]:
    req = Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace"), dict(resp.headers)
    except HTTPError as exc:
        body_text = exc.read().decode("utf-8", errors="replace")
        try:
            parsed: Any = json.loads(body_text)
        except Exception:
            parsed = body_text
        raise ImageGenError(f"HTTP {exc.code}", status=exc.code, body=parsed) from exc
    except URLError as exc:
        raise ImageGenError(f"Connection failed: {exc}") from exc
```

- [ ] **Step 2: Sanity-check the module still imports**

```bash
python -c "import sys; sys.path.insert(0, 'generate-images/scripts'); import generate_image; print('ok')"
```
Expected: `ok`.

- [ ] **Step 3: Run the existing test suite to ensure nothing regressed**

```bash
python -m unittest tests.test_generate_image -v
```
Expected: all previous tests still `OK`.

- [ ] **Step 4: Commit**

```bash
git add generate-images/scripts/generate_image.py
git commit -m "feat: add _request_multipart helper for multipart POSTs"
```

---

## Task 7: `_edit_images_endpoint`

**Files:**
- Modify: `generate-images/scripts/generate_image.py` (add new function next to `_generate_images_endpoint`)

- [ ] **Step 1: Implement `_edit_images_endpoint`**

After `_generate_images_endpoint` (around line 207), add:

```python
def _edit_images_endpoint(
    *,
    base_url: str,
    api_key: str,
    prompt: str,
    api_model: str,
    quality: str,
    size: str,
    input_images: list,  # list of (raw_bytes, mime, filename)
    output_dir: Optional[Path],
) -> Dict[str, Any]:
    fields = {
        "model": api_model,
        "prompt": prompt,
        "size": size,
        "n": "1",
        "quality": quality,
    }
    files = [("image", fname, raw, mime) for (raw, mime, fname) in input_images]
    body, boundary = _build_multipart_body(fields, files)
    _, raw_resp, _ = _request_multipart(
        f"{base_url}/images/edits",
        api_key=api_key,
        body=body,
        boundary=boundary,
        timeout=300,
    )
    data = json.loads(raw_resp)
    items = data.get("data") or []
    if not items:
        raise ImageGenError("Images edits endpoint returned no data", body=data)
    first = items[0]
    b64 = first.get("b64_json") if isinstance(first, dict) else None
    image_url = first.get("url") if isinstance(first, dict) else None
    if isinstance(b64, str) and b64:
        path = _save_b64_image(b64, prefix=f"edit_{api_model}", output_dir=output_dir)
        return {"image": str(path), "image_source": "b64_json", "mode_used": "edit"}
    if isinstance(image_url, str) and image_url:
        try:
            path = _download_image(image_url, output_dir=output_dir)
            return {"image": str(path), "image_source": "url_download", "url": image_url, "mode_used": "edit"}
        except Exception:
            return {"image": image_url, "image_source": "url", "mode_used": "edit"}
    raise ImageGenError("Images edits endpoint returned neither b64_json nor url", body=data)
```

- [ ] **Step 2: Sanity-check the module imports**

```bash
python -c "import sys; sys.path.insert(0, 'generate-images/scripts'); import generate_image; print(generate_image._edit_images_endpoint.__name__)"
```
Expected: `_edit_images_endpoint`.

- [ ] **Step 3: Run the test suite**

```bash
python -m unittest tests.test_generate_image -v
```
Expected: all `OK`.

- [ ] **Step 4: Commit**

```bash
git add generate-images/scripts/generate_image.py
git commit -m "feat: add _edit_images_endpoint for /v1/images/edits"
```

---

## Task 8: `_edit_responses_endpoint`

**Files:**
- Modify: `generate-images/scripts/generate_image.py` (add function next to `_generate_responses_endpoint`)

- [ ] **Step 1: Implement `_edit_responses_endpoint`**

After `_generate_responses_endpoint` (around line 302), add:

```python
def _edit_responses_endpoint(
    *,
    base_url: str,
    api_key: str,
    prompt: str,
    api_model: str,
    quality: str,
    size: str,
    responses_model: str,
    input_images: list,  # list of (raw_bytes, mime, filename)
    output_dir: Optional[Path],
) -> Dict[str, Any]:
    content: list = []
    for raw, mime, _fname in input_images:
        b64 = base64.b64encode(raw).decode("ascii")
        content.append({
            "type": "input_image",
            "image_url": f"data:{mime};base64,{b64}",
        })
    content.append({"type": "input_text", "text": prompt})

    payload = {
        "model": responses_model,
        "store": False,
        "stream": True,
        "instructions": (
            "You are an assistant that must fulfill image generation requests "
            "by using the image_generation tool when provided. When the user "
            "supplies reference images alongside the prompt, treat them as "
            "authoritative source material for the image_generation tool call."
        ),
        "input": [{
            "type": "message",
            "role": "user",
            "content": content,
        }],
        "tools": [{
            "type": "image_generation",
            "model": api_model,
            "size": size,
            "quality": quality,
            "output_format": "png",
            "background": "opaque",
            "partial_images": 1,
        }],
        "tool_choice": {
            "type": "allowed_tools",
            "mode": "required",
            "tools": [{"type": "image_generation"}],
        },
    }
    _, raw, _ = _request_json(
        "POST",
        f"{base_url}/responses",
        api_key=api_key,
        payload=payload,
        timeout=300,
        accept="text/event-stream",
    )

    image_b64 = None
    events: list = []
    errors: list = []
    for event_name, data_text in _iter_sse_events(raw):
        if data_text == "[DONE]":
            continue
        try:
            event = json.loads(data_text)
        except Exception:
            continue
        event_type = event.get("type") or event_name
        if event_type:
            events.append(event_type)
        if event_type == "response.image_generation_call.partial_image":
            partial = event.get("partial_image_b64")
            if isinstance(partial, str) and partial:
                image_b64 = partial
        elif event_type == "response.output_item.done":
            item = event.get("item") or {}
            if isinstance(item, dict) and item.get("type") == "image_generation_call":
                result = item.get("result")
                if isinstance(result, str) and result:
                    image_b64 = result
        elif event_type == "response.completed":
            response = event.get("response") or {}
            for item in response.get("output", []) if isinstance(response, dict) else []:
                if isinstance(item, dict) and item.get("type") == "image_generation_call":
                    result = item.get("result")
                    if isinstance(result, str) and result:
                        image_b64 = result
        elif event_type in {"response.failed", "error"}:
            errors.append(event)

    if not image_b64:
        raise ImageGenError(
            "Responses endpoint returned no image_generation result",
            body={"events_tail": events[-12:], "errors": errors[:2]},
        )

    path = _save_b64_image(image_b64, prefix=f"edit_{api_model}", output_dir=output_dir)
    return {
        "image": str(path),
        "image_source": "responses_image_generation",
        "events_tail": events[-12:],
        "mode_used": "edit",
    }
```

- [ ] **Step 2: Sanity-check import**

```bash
python -c "import sys; sys.path.insert(0, 'generate-images/scripts'); import generate_image; print(generate_image._edit_responses_endpoint.__name__)"
```
Expected: `_edit_responses_endpoint`.

- [ ] **Step 3: Run test suite**

```bash
python -m unittest tests.test_generate_image -v
```
Expected: all `OK`.

- [ ] **Step 4: Commit**

```bash
git add generate-images/scripts/generate_image.py
git commit -m "feat: add _edit_responses_endpoint for Responses image edits"
```

---

## Task 9: Wire CLI `--input-image` + main() routing

**Files:**
- Modify: `generate-images/scripts/generate_image.py` (`_parse_args` + `main`)

- [ ] **Step 1: Add `--input-image` to `_parse_args`**

In `_parse_args` (around line 305-322), after the `--output-dir` argument, add:

```python
    parser.add_argument(
        "--input-image",
        action="append",
        default=[],
        metavar="SRC",
        dest="input_image",
        help="Reference image for image-to-image editing. Local path, http(s) URL, "
             "or data: URL. Repeat for multiple reference images.",
    )
```

- [ ] **Step 2: Update `main()` to resolve inputs and route**

Replace the body of `main()` (currently from `args = _parse_args(argv)` through the final `_print_json(...)` call). The new `main()`:

```python
def main(argv: list[str]) -> None:
    args = _parse_args(argv)
    if not args.api_key:
        _print_json({
            "success": False,
            "error_type": "auth_required",
            "error": "Set OPENAI_IMAGE_API_KEY or pass --api-key.",
        }, exit_code=2)

    model = args.model if args.model in MODELS else DEFAULT_MODEL
    quality = MODELS[model]["quality"]
    base_url = _normalize_base_url(args.base_url)
    size = SIZES[args.aspect]
    output_dir = Path(args.output_dir).expanduser() if args.output_dir else None

    try:
        input_images = [_resolve_input_image(spec) for spec in args.input_image]
    except ImageGenError as exc:
        _print_json({
            "success": False,
            "error_type": "invalid_input_image",
            "error": str(exc),
            "input_images_requested": args.input_image,
        }, exit_code=2)

    editing = bool(input_images)

    modes = ["images", "responses"] if args.api_mode == "auto" else [args.api_mode]
    errors = []
    for mode in modes:
        try:
            if mode == "images":
                if editing:
                    generated = _edit_images_endpoint(
                        base_url=base_url,
                        api_key=args.api_key,
                        prompt=args.prompt,
                        api_model=args.api_model,
                        quality=quality,
                        size=size,
                        input_images=input_images,
                        output_dir=output_dir,
                    )
                else:
                    generated = _generate_images_endpoint(
                        base_url=base_url,
                        api_key=args.api_key,
                        prompt=args.prompt,
                        api_model=args.api_model,
                        quality=quality,
                        size=size,
                        output_dir=output_dir,
                    )
            else:
                if editing:
                    generated = _edit_responses_endpoint(
                        base_url=base_url,
                        api_key=args.api_key,
                        prompt=args.prompt,
                        api_model=args.api_model,
                        quality=quality,
                        size=size,
                        responses_model=args.responses_model,
                        input_images=input_images,
                        output_dir=output_dir,
                    )
                else:
                    generated = _generate_responses_endpoint(
                        base_url=base_url,
                        api_key=args.api_key,
                        prompt=args.prompt,
                        api_model=args.api_model,
                        quality=quality,
                        size=size,
                        responses_model=args.responses_model,
                        output_dir=output_dir,
                    )
            result = {
                "success": True,
                "provider": "openai-compatible",
                "model": model,
                "api_model": args.api_model,
                "api_mode": mode,
                "responses_model": args.responses_model if mode == "responses" else None,
                "size": size,
                "quality": quality,
                "prompt": args.prompt,
                **generated,
            }
            if editing:
                result["input_images"] = len(input_images)
            _print_json(result)
        except ImageGenError as exc:
            errors.append({
                "api_mode": mode,
                "status": exc.status,
                "error": str(exc),
                "body": exc.body,
            })
            if args.api_mode == "auto" and mode == "images" and _looks_like_endpoint_unsupported(exc):
                continue
            break
        except Exception as exc:
            errors.append({"api_mode": mode, "error": str(exc)})
            break

    failure_payload = {
        "success": False,
        "provider": "openai-compatible",
        "model": model,
        "api_model": args.api_model,
        "api_mode": args.api_mode,
        "size": size,
        "quality": quality,
        "prompt": args.prompt,
        "errors": errors,
        "error_type": "api_error",
        "error": errors[-1]["error"] if errors else "Image generation failed",
    }
    if editing:
        failure_payload["input_images"] = len(input_images)
    _print_json(failure_payload, exit_code=1)
```

- [ ] **Step 3: Verify `--help` shows the new flag**

```bash
python generate-images/scripts/generate_image.py --help | grep -- '--input-image'
```
Expected: line containing `--input-image SRC` and the help text.

- [ ] **Step 4: Verify invalid-input fast-fail (no API call)**

```bash
OPENAI_IMAGE_API_KEY=fake python generate-images/scripts/generate_image.py \
  --prompt "test" \
  --input-image /nonexistent/file.png
```
Expected: JSON with `"error_type": "invalid_input_image"` and exit code 2. (Confirm with `echo $?` immediately after.)

- [ ] **Step 5: Run the test suite**

```bash
python -m unittest tests.test_generate_image -v
```
Expected: all `OK`.

- [ ] **Step 6: Commit**

```bash
git add generate-images/scripts/generate_image.py
git commit -m "feat: wire --input-image CLI flag and route to edit endpoints"
```

---

## Task 10: Update `SKILL.md`

**Files:**
- Modify: `generate-images/SKILL.md`

- [ ] **Step 1: Add workflow note for image-to-image**

In `generate-images/SKILL.md`, find the `## Workflow` section. Replace item 1:

Old:
```markdown
1. Clarify only if needed: prompt content, aspect ratio (`landscape`, `square`, `portrait`), and output location.
```

New:
```markdown
1. Clarify only if needed: prompt content, aspect ratio (`landscape`, `square`, `portrait`), output location, and any reference images for image-to-image editing.
```

- [ ] **Step 2: Add the "Image-to-Image" section**

After the `## Workflow` section and before `## Script`, insert:

```markdown
## Image-to-Image

Pass one or more reference images with `--input-image` to switch the script
into editing mode. Sources: local file path, `http(s)://` URL, or `data:` URL.
Repeat the flag for multiple images.

Single image:

```bash
python "$SKILL_DIR/scripts/generate_image.py" \
  --prompt "Turn this into a watercolor postcard" \
  --input-image ./photo.png \
  --aspect square
```

Multiple images (e.g., character + scene composition):

```bash
python "$SKILL_DIR/scripts/generate_image.py" \
  --prompt "Place the character into the second scene" \
  --input-image ./character.png \
  --input-image https://example.com/scene.jpg
```

Inline base64 from an agent's memory:

```bash
python "$SKILL_DIR/scripts/generate_image.py" \
  --prompt "Stylize as 80s anime" \
  --input-image 'data:image/png;base64,iVBOR...'
```

Behavior:
- Routes to `/v1/images/edits` (images mode) or `image_generation` with `input_image` content (responses mode).
- The `auto` mode fallback (images → responses on endpoint-unsupported errors) applies to editing too.
- On success the JSON adds `"input_images": <count>` and `"mode_used": "edit"`.
- No `--input-image` → behavior unchanged from text-to-image.

Masks/inpainting are intentionally not supported.
```

- [ ] **Step 3: Commit**

```bash
git add generate-images/SKILL.md
git commit -m "docs(skill): document --input-image image-to-image flow"
```

---

## Task 11: Update `README.md`

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Add a Features bullet**

In the `## Features` section (around line 5-12), add a new bullet after the existing five:

```markdown
- Image-to-image editing: pass reference images via `--input-image` (local path, URL, or `data:` URL; repeatable).
```

- [ ] **Step 2: Add Usage examples**

In `## Usage` → `### Direct CLI`, after the existing two `bash` blocks and before `The script prints a JSON result on success:`, insert:

```markdown
For image-to-image editing, pass one or more reference images:

```bash
# Single image
OPENAI_IMAGE_API_KEY="..." \
python generate-images/scripts/generate_image.py \
  --prompt "Turn this photo into a watercolor postcard" \
  --input-image ./photo.png \
  --aspect square

# Multiple references + a remote URL
python generate-images/scripts/generate_image.py \
  --prompt "Place the character into the second scene" \
  --input-image ./character.png \
  --input-image https://example.com/scene.jpg
```
```

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs(readme): document --input-image flag and examples"
```

---

## Task 12: End-to-end manual smoke test

**Files:** none modified — this task is verification only.

This task requires the user's real OpenAI-compatible endpoint and API key. If the runtime executing this plan doesn't have them, surface the manual checklist back to the user with the commands ready to copy.

- [ ] **Step 1: Text-to-image regression check (no `--input-image`)**

```bash
OPENAI_IMAGE_API_KEY="$YOUR_KEY" \
OPENAI_IMAGE_BASE_URL="$YOUR_BASE_URL" \
OPENAI_IMAGE_API_MODE=auto \
python generate-images/scripts/generate_image.py \
  --prompt "A square watercolor postcard of a red sailboat at sunrise" \
  --aspect square
```
Expected: JSON `"success": true`, file written, no `input_images` field in output.

- [ ] **Step 2: Single local-file edit**

Use any PNG/JPEG you have on disk (e.g., a screenshot):

```bash
python generate-images/scripts/generate_image.py \
  --prompt "Convert to high-contrast pencil sketch" \
  --input-image /path/to/sample.png
```
Expected: JSON `"success": true`, `"mode_used": "edit"`, `"input_images": 1`, file path written.

- [ ] **Step 3: Multi-image edit**

```bash
python generate-images/scripts/generate_image.py \
  --prompt "Place the subject from the first image into the scene of the second" \
  --input-image /path/to/subject.png \
  --input-image /path/to/scene.png
```
Expected: success JSON with `"input_images": 2`.

- [ ] **Step 4: data: URL edit (smallest viable input)**

Build a data URL from an existing PNG:

```bash
B64=$(base64 < /path/to/sample.png | tr -d '\n')
python generate-images/scripts/generate_image.py \
  --prompt "Add a soft vignette" \
  --input-image "data:image/png;base64,$B64"
```
Expected: success JSON.

- [ ] **Step 5: Force `responses` mode for an edit**

```bash
python generate-images/scripts/generate_image.py \
  --prompt "Make it look like a Studio Ghibli still" \
  --input-image /path/to/sample.png \
  --api-mode responses
```
Expected: success JSON with `"api_mode": "responses"`, `"mode_used": "edit"`.

- [ ] **Step 6: Confirm test suite still passes**

```bash
python -m unittest tests.test_generate_image -v
```
Expected: all `OK`.

- [ ] **Step 7: No commit needed for this task.** Report results to the user.

---

## Self-Review Notes (for the plan author)

Spec coverage cross-check:

| Spec section | Tasks |
| --- | --- |
| §3 CLI surface | Task 9 |
| §4 Routing | Task 9 |
| §5 Input resolution | Tasks 2, 3, 4 |
| §6 Images edits endpoint | Tasks 5, 6, 7 |
| §7 Responses edits | Task 8 |
| §8 main() changes | Task 9 |
| §9 Error handling | Task 9 (fast-fail), Tasks 7/8 (API errors) |
| §10 Testing | Task 12 (manual) + unit tests in 2-5 |
| §11 Docs | Tasks 10, 11 |
| §12 Compatibility | Task 9 (editing-only JSON fields) + Task 12 step 1 (regression) |
