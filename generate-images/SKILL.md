---
name: generate-images
description: Generate images from text prompts using the current agent's image generation tool when available, or a bundled OpenAI-compatible script. Use when the user asks to create, draw, render, generate, or test image generation; when routing through a custom API URL/API key; when using gpt-image-2 tiers; or when a provider requires Responses image_generation instead of /images/generations.
---

# Generate Images

Use this skill to turn a text prompt into an image and save or return the image path/URL. Prefer the active image generation tool when the current agent runtime provides one and it is already configured. Use the bundled script when the user provides a custom OpenAI-compatible API URL/key, needs a repeatable CLI command, or the provider only supports the Responses `image_generation` tool.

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

1. Clarify only if needed: prompt content, aspect ratio (`landscape`, `square`, `portrait`), and output location.
2. If the current agent runtime has an image generation tool and the user did not specify a custom endpoint, call it directly.
3. If using a custom endpoint, run `scripts/generate_image.py`.
4. Verify the output exists and is a valid image (`file <path>` is enough for PNG/JPEG).
5. Return the image path/URL plus the model, API mode, size, and any error if generation failed.

## Script

`scripts/generate_image.py` is dependency-light and uses Python stdlib HTTP only. It supports:

- API key env: `OPENAI_IMAGE_API_KEY`, fallback `OPENAI_API_KEY`
- Base URL env: `OPENAI_IMAGE_BASE_URL`, fallback `OPENAI_IMAGE_API_URL`, default `https://api.openai.com/v1`
- Skill model tier env: `OPENAI_IMAGE_MODEL`, default `gpt-image-2-medium`
- Provider model env: `OPENAI_IMAGE_API_MODEL`, default `gpt-image-2`
- API mode env: `OPENAI_IMAGE_API_MODE` = `images`, `responses`, or `auto`
- Responses host model env: `OPENAI_IMAGE_RESPONSES_MODEL`, default `gpt-5.4`
- Output directory env: `GENERATE_IMAGES_OUTPUT_DIR`, fallback `IMAGE_OUTPUT_DIR`, default `/tmp/generate-images-cache`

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

## Model Notes

Skill model tiers map to OpenAI quality:

| Skill model | API quality |
| --- | --- |
| `gpt-image-2-low` | `low` |
| `gpt-image-2-medium` | `medium` |
| `gpt-image-2-high` | `high` |

Canonical OpenAI uses `model=gpt-image-2` plus `quality`. Some proxies expose `gpt-image-2-medium` as the model name. In that case set `OPENAI_IMAGE_API_MODEL=gpt-image-2-medium`.

If `/v1/models` lists a model but generation fails with `endpoint not supported`, switch from `images` mode to `responses` mode.
