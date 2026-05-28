#!/usr/bin/env python3
"""Generate images via OpenAI-compatible Images or Responses APIs.

This script intentionally avoids third-party dependencies so a skill user can
run it in minimal environments. It reads credentials from environment variables
or CLI flags and writes generated image bytes to disk.
"""

from __future__ import annotations

import argparse
import base64
import datetime as _dt
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen


MODELS: Dict[str, Dict[str, str]] = {
    "gpt-image-2-low": {"quality": "low"},
    "gpt-image-2-medium": {"quality": "medium"},
    "gpt-image-2-high": {"quality": "high"},
}

DEFAULT_MODEL = "gpt-image-2-medium"
DEFAULT_API_MODEL = "gpt-image-2"
DEFAULT_RESPONSES_MODEL = "gpt-5.4"
DEFAULT_API_MODE = "auto"

SIZES = {
    "landscape": "1536x1024",
    "square": "1024x1024",
    "portrait": "1024x1536",
}


def _looks_like_size(value: str) -> bool:
    """True if value is WIDTHxHEIGHT with positive integers."""
    parts = value.split("x")
    if len(parts) != 2:
        return False
    return all(p.isdigit() and int(p) > 0 for p in parts)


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
    params = [p.strip() for p in head.split(";")]
    if "base64" not in params[1:]:
        raise ImageGenError("invalid data: URL (only ;base64 is supported)")
    mime = params[0] or "application/octet-stream"
    if not mime.startswith("image/"):
        raise ImageGenError(f"data: URL is not an image (mime={mime})")
    try:
        raw = base64.b64decode(payload, validate=True)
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


class ImageGenError(RuntimeError):
    def __init__(self, message: str, *, status: Optional[int] = None, body: Any = None):
        super().__init__(message)
        self.status = status
        self.body = body


def _json_default(value: Any) -> str:
    return str(value)


def _print_json(payload: Dict[str, Any], exit_code: int = 0) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=_json_default))
    raise SystemExit(exit_code)


def _normalize_base_url(value: str) -> str:
    parsed = urlsplit(value.strip())
    path = parsed.path.rstrip("/")
    if not path:
        path = "/v1"
    return urlunsplit((parsed.scheme, parsed.netloc, path, parsed.query, parsed.fragment)).rstrip("/")


def _request_json(
    method: str,
    url: str,
    *,
    api_key: str,
    payload: Optional[Dict[str, Any]] = None,
    timeout: int = 180,
    accept: str = "application/json",
) -> Tuple[int, str, Dict[str, str]]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": accept,
        },
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace"), dict(resp.headers)
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed: Any = json.loads(body)
        except Exception:
            parsed = body
        raise ImageGenError(f"HTTP {exc.code}", status=exc.code, body=parsed) from exc
    except URLError as exc:
        raise ImageGenError(f"Connection failed: {exc}") from exc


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


def _iter_sse_events(raw: str) -> Iterable[Tuple[Optional[str], str]]:
    for block in raw.split("\n\n"):
        event_name = None
        data_lines = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[len("event:"):].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:"):].strip())
        if data_lines:
            yield event_name, "\n".join(data_lines)


def _decode_error_message(body: Any) -> str:
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error.get("code") or error)
        return str(body)
    return str(body)


def _looks_like_endpoint_unsupported(exc: ImageGenError) -> bool:
    text = _decode_error_message(exc.body).lower()
    markers = (
        "endpoint not supported",
        "not supported",
        "unsupported",
        "convert_request_failed",
        "model_not_found",
        "no available channel",
    )
    return exc.status in {400, 404, 500, 503} and any(marker in text for marker in markers)


def _output_dir() -> Path:
    explicit = (
        os.getenv("GENERATE_IMAGES_OUTPUT_DIR", "").strip()
        or os.getenv("IMAGE_OUTPUT_DIR", "").strip()
    )
    if explicit:
        return Path(explicit).expanduser()
    return Path("/tmp/generate-images-cache")


def _save_b64_image(b64_data: str, *, prefix: str = "image", output_dir: Optional[Path] = None) -> Path:
    out_dir = output_dir or _output_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"{prefix}_{ts}_{uuid.uuid4().hex[:8]}.png"
    path.write_bytes(base64.b64decode(b64_data))
    return path


def _download_image(url: str, *, output_dir: Optional[Path] = None) -> Path:
    out_dir = output_dir or _output_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(urlsplit(url).path).suffix or ".png"
    ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"image_{ts}_{uuid.uuid4().hex[:8]}{suffix}"
    req = Request(url, headers={"User-Agent": "generate-images-skill"})
    with urlopen(req, timeout=180) as resp:
        path.write_bytes(resp.read())
    return path


def _generate_images_endpoint(
    *,
    base_url: str,
    api_key: str,
    prompt: str,
    api_model: str,
    quality: str,
    size: str,
    output_dir: Optional[Path],
) -> Dict[str, Any]:
    payload = {
        "model": api_model,
        "prompt": prompt,
        "size": size,
        "n": 1,
        "quality": quality,
    }
    _, raw, _ = _request_json(
        "POST",
        f"{base_url}/images/generations",
        api_key=api_key,
        payload=payload,
        timeout=240,
    )
    data = json.loads(raw)
    items = data.get("data") or []
    if not items:
        raise ImageGenError("Images endpoint returned no data", body=data)
    first = items[0]
    b64 = first.get("b64_json") if isinstance(first, dict) else None
    image_url = first.get("url") if isinstance(first, dict) else None
    if isinstance(b64, str) and b64:
        path = _save_b64_image(b64, prefix=f"image_{api_model}", output_dir=output_dir)
        return {"image": str(path), "image_source": "b64_json"}
    if isinstance(image_url, str) and image_url:
        try:
            path = _download_image(image_url, output_dir=output_dir)
            return {"image": str(path), "image_source": "url_download", "url": image_url}
        except Exception:
            return {"image": image_url, "image_source": "url"}
    raise ImageGenError("Images endpoint returned neither b64_json nor url", body=data)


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


def _generate_responses_endpoint(
    *,
    base_url: str,
    api_key: str,
    prompt: str,
    api_model: str,
    quality: str,
    size: str,
    responses_model: str,
    output_dir: Optional[Path],
) -> Dict[str, Any]:
    payload = {
        "model": responses_model,
        "store": False,
        "stream": True,
        "instructions": (
            "You are an assistant that must fulfill image generation requests "
            "by using the image_generation tool when provided."
        ),
        "input": [{
            "type": "message",
            "role": "user",
            "content": [{"type": "input_text", "text": prompt}],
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
    events = []
    errors = []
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

    path = _save_b64_image(image_b64, prefix=f"image_{api_model}", output_dir=output_dir)
    return {
        "image": str(path),
        "image_source": "responses_image_generation",
        "events_tail": events[-12:],
    }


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


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate an image and save it to disk.")
    parser.add_argument("--prompt", required=True, help="Text prompt to render.")
    parser.add_argument("--aspect", choices=sorted(SIZES), default=os.getenv("OPENAI_IMAGE_ASPECT", "landscape"))
    parser.add_argument(
        "--size",
        default=None,
        metavar="WxH",
        help="Explicit WIDTHxHEIGHT (e.g. 2048x1024). Overrides --aspect when both are given. "
             "Provider must accept the value.",
    )
    parser.add_argument("--api-key", default=os.getenv("OPENAI_IMAGE_API_KEY") or os.getenv("OPENAI_API_KEY"))
    parser.add_argument("--base-url", default=os.getenv("OPENAI_IMAGE_BASE_URL") or os.getenv("OPENAI_IMAGE_API_URL") or "https://api.openai.com/v1")
    parser.add_argument("--model", default=os.getenv("OPENAI_IMAGE_MODEL", DEFAULT_MODEL), help="Skill tier model.")
    parser.add_argument("--api-model", default=os.getenv("OPENAI_IMAGE_API_MODEL", DEFAULT_API_MODEL), help="Provider model name.")
    parser.add_argument("--api-mode", choices=("auto", "images", "responses"), default=os.getenv("OPENAI_IMAGE_API_MODE", DEFAULT_API_MODE))
    parser.add_argument("--responses-model", default=os.getenv("OPENAI_IMAGE_RESPONSES_MODEL", DEFAULT_RESPONSES_MODEL))
    parser.add_argument(
        "--output-dir",
        default=(
            os.getenv("GENERATE_IMAGES_OUTPUT_DIR")
            or os.getenv("IMAGE_OUTPUT_DIR")
        ),
    )
    parser.add_argument(
        "--input-image",
        action="append",
        default=[],
        metavar="SRC",
        dest="input_image",
        help="Reference image for image-to-image editing. Local path, http(s) URL, "
             "or data: URL. Repeat for multiple reference images.",
    )
    return parser.parse_args(argv)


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
    if args.size is not None:
        if not _looks_like_size(args.size):
            _print_json({
                "success": False,
                "error_type": "invalid_size",
                "error": f"Invalid --size {args.size!r}; expected WIDTHxHEIGHT (positive integers).",
            }, exit_code=2)
        size = args.size
    else:
        size = SIZES[args.aspect]
    output_dir = Path(args.output_dir).expanduser() if args.output_dir else None

    input_images: list = []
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


if __name__ == "__main__":
    main(sys.argv[1:])
