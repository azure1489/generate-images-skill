---
name: generate-images
description: Generate images from text prompts, optionally with reference images, using the current agent's image generation tool when available, or a bundled OpenAI-compatible script. Use when the user asks to create, draw, render, generate, edit, restyle, combine, or test image generation; when routing through a custom API URL/API key; when using gpt-image-2 tiers; or when a provider requires Responses image_generation instead of /images/generations.
---

# Generate Images

Use this skill to turn a text prompt, optionally with one or more reference images, into an image and save or return the image path/URL. Prefer the active image generation tool when the current agent runtime provides one and it is already configured. Use the bundled script when the user provides a custom OpenAI-compatible API URL/key, needs a repeatable CLI command, or the provider only supports the Responses `image_generation` tool.

Never write API keys into repo files. Pass keys through environment variables for a single command or rely on the user's shell/config.

## Quick Start

For a custom OpenAI-compatible provider:

```bash
OPENAI_IMAGE_API_KEY="..." \
OPENAI_IMAGE_BASE_URL="https://provider.example/" \
OPENAI_IMAGE_MODEL="gpt-image-2-medium" \
OPENAI_IMAGE_API_MODEL="gpt-image-2-medium" \
OPENAI_IMAGE_API_MODE="auto" \
python "$SKILL_DIR/scripts/generate_image.py" \
  --prompt "A square watercolor postcard of a red sailboat at sunrise" \
  --aspect square
```

For providers that reject `/images/generations` but support Responses `image_generation`, set:

```bash
OPENAI_IMAGE_API_MODE="responses"
OPENAI_IMAGE_RESPONSES_MODEL="gpt-5.4"
```

## Workflow

1. Clarify only if needed: prompt content, reference image(s), aspect ratio (`landscape`, `square`, `portrait`) or an explicit `--size WIDTHxHEIGHT`, and output location.
2. If the current agent runtime has an image generation tool and the user did not specify a custom endpoint, call it directly.
3. If using a custom endpoint, run `scripts/generate_image.py`. When the user provides reference images, pass each one with `--input-image`.
4. Verify the output exists and is a valid image (`file <path>` is enough for PNG/JPEG).
5. Return the image path/URL plus the model, API mode, size, and any error if generation failed.

## Image-to-Image

Pass one or more reference images with `--input-image`. The flag accepts local file paths, `http(s)` URLs, or `data:` URLs, and can be repeated for multiple reference images.

Single reference image:

```bash
python "$SKILL_DIR/scripts/generate_image.py" \
  --prompt "Turn this into a watercolor postcard" \
  --input-image ./photo.png \
  --aspect square
```

Multiple reference images:

```bash
python "$SKILL_DIR/scripts/generate_image.py" \
  --prompt "Place the character from the first image into the second scene" \
  --input-image ./character.png \
  --input-image https://example.com/scene.jpg \
  --aspect landscape
```

With `--input-image`, `images` mode calls `/v1/images/edits`; `responses` mode sends the reference images as `input_image` blocks to the Responses `image_generation` tool. `auto` mode tries `images` first and falls back to `responses` for endpoint-unsupported errors.

## Script

`scripts/generate_image.py` is dependency-light and uses Python stdlib HTTP only. It supports:

- API key env: `OPENAI_IMAGE_API_KEY`, fallback `OPENAI_API_KEY`
- Base URL env: `OPENAI_IMAGE_BASE_URL`, fallback `OPENAI_IMAGE_API_URL`, default `https://api.openai.com/v1`
- Skill model tier env: `OPENAI_IMAGE_MODEL`, default `gpt-image-2-medium`
- Provider model env: `OPENAI_IMAGE_API_MODEL`, default `gpt-image-2`
- API mode env: `OPENAI_IMAGE_API_MODE` = `images`, `responses`, or `auto`
- Responses host model env: `OPENAI_IMAGE_RESPONSES_MODEL`, default `gpt-5.4`
- Output directory env: `GENERATE_IMAGES_OUTPUT_DIR`, fallback `IMAGE_OUTPUT_DIR`, default `/tmp/generate-images-cache`
- Reference images via repeatable CLI flag: `--input-image SRC`
- Aspect presets: `--aspect landscape|square|portrait` (defaults to `landscape` or `OPENAI_IMAGE_ASPECT`)
- Explicit size bypass: `--size WIDTHxHEIGHT` (e.g. `--size 2048x1024`); overrides `--aspect` when both are given. The provider must accept the value — the script only validates `WxH` shape, not whether the provider supports that resolution.

CLI flags override env vars:

```bash
python "$SKILL_DIR/scripts/generate_image.py" \
  --prompt "Minimal robot painting a sunrise" \
  --aspect square \
  --base-url "https://newapi.833233.xyz/" \
  --api-mode responses \
  --api-model gpt-image-2-medium \
  --responses-model gpt-5.4
```

The script prints JSON:

```json
{
  "success": true,
  "image": "/tmp/generate-images-cache/image_....png",
  "model": "gpt-image-2-medium",
  "api_model": "gpt-image-2-medium",
  "api_mode": "responses",
  "size": "1024x1024"
}
```

Successful edit calls include `input_images` with the number of resolved reference images and `mode_used: "edit"`. If a reference image cannot be resolved, the script exits before calling the API and returns `error_type: "invalid_input_image"` with `input_images_requested`.

## Model Notes

Skill model tiers map to OpenAI quality:

| Skill model | API quality |
| --- | --- |
| `gpt-image-2-low` | `low` |
| `gpt-image-2-medium` | `medium` |
| `gpt-image-2-high` | `high` |

Canonical OpenAI uses `model=gpt-image-2` plus `quality`. Some proxies expose `gpt-image-2-medium` as the model name. In that case set `OPENAI_IMAGE_API_MODEL=gpt-image-2-medium`.

If `/v1/models` lists a model but generation fails with `endpoint not supported`, switch from `images` mode to `responses` mode.
