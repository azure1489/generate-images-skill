# generate-images

A portable agent skill for turning text prompts, optionally with reference images, into images. It prefers the host agent runtime's built-in image tool when one is available, and falls back to a bundled, dependency-light Python script that talks to any OpenAI-compatible image API (including providers that only expose the Responses `image_generation` tool).

## Features

- Works across agent runtimes — Claude Code, Codex, Cursor, and any harness that loads file-based skills.
- No SDK dependency. The bundled script uses only the Python standard library.
- Supports both `/images/generations` and Responses `image_generation` endpoints, with an `auto` mode.
- Supports image-to-image editing with text plus one or more reference images through the same script.
- Configurable through environment variables or CLI flags; never writes API keys to disk.
- Maps skill model tiers (`gpt-image-2-low|medium|high`) to provider `quality`.

## Repository Layout

```text
generate-images-skill/
├── README.md                              # This file
├── install-generate-images-skill-prompt.md # Agent prompt for installing the skill from GitHub
└── generate-images/                       # The skill itself — copy this into your runtime's skills dir
    ├── SKILL.md                           # Skill definition + usage docs (with YAML frontmatter)
    ├── agents/openai.yaml                 # Agent runtime interface metadata
    └── scripts/generate_image.py          # Dependency-light CLI for OpenAI-compatible providers
```

## Installation

Copy the `generate-images/` directory into your agent runtime's user skills directory. Common locations:

| Runtime | Skills directory |
| --- | --- |
| Claude Code | `~/.claude/skills/` |
| Codex CLI | `~/.codex/skills/` |
| Cursor | `~/.cursor/skills/` |

```bash
# Example: Claude Code
cp -R generate-images ~/.claude/skills/generate-images
chmod +x ~/.claude/skills/generate-images/scripts/generate_image.py
```

After copying, restart or reload your agent runtime so it discovers the new skill.

### Verify

The installed tree must contain:

```text
<SKILLS_DIR>/generate-images/SKILL.md
<SKILLS_DIR>/generate-images/agents/openai.yaml
<SKILLS_DIR>/generate-images/scripts/generate_image.py
```

`SKILL.md` must start with YAML frontmatter that includes `name: generate-images` and a non-empty `description`.

### Smoke Test

```bash
python ~/.claude/skills/generate-images/scripts/generate_image.py --help
```

Do not run a real generation request unless you have a valid API key ready.

## Usage

### From within an agent

After reload, ask the agent something like:

> Use generate-images to create a square watercolor postcard of a red sailboat at sunrise.

The agent will either invoke its built-in image tool (when configured) or run `scripts/generate_image.py`.

### Direct CLI

For a custom OpenAI-compatible provider:

```bash
OPENAI_IMAGE_API_KEY="..." \
OPENAI_IMAGE_BASE_URL="https://provider.example/" \
OPENAI_IMAGE_MODEL="gpt-image-2-medium" \
OPENAI_IMAGE_API_MODEL="gpt-image-2-medium" \
OPENAI_IMAGE_API_MODE="auto" \
python generate-images/scripts/generate_image.py \
  --prompt "A square watercolor postcard of a red sailboat at sunrise" \
  --aspect square
```

For providers that reject `/images/generations` but support Responses `image_generation`:

```bash
OPENAI_IMAGE_API_MODE="responses"
OPENAI_IMAGE_RESPONSES_MODEL="gpt-5.4"
```

The script prints a JSON result on success:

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

### Custom resolution

The `--aspect {landscape,square,portrait}` presets map to `1536x1024`, `1024x1024`, and `1024x1536`. To request any other resolution your provider supports, use `--size WIDTHxHEIGHT`; it overrides `--aspect` when both are given. The script only validates the `WxH` shape — whether the provider accepts that resolution is up to the provider.

```bash
python generate-images/scripts/generate_image.py \
  --prompt "Ultra-wide cinematic landscape of a desert highway at dusk" \
  --size 2048x1024
```

### Image-to-image

Pass one or more reference images with `--input-image`. Sources can be local paths, `http(s)` URLs, or `data:` URLs.

```bash
OPENAI_IMAGE_API_KEY="..." \
OPENAI_IMAGE_BASE_URL="https://provider.example/" \
OPENAI_IMAGE_API_MODE="auto" \
python generate-images/scripts/generate_image.py \
  --prompt "Turn this product photo into a clean studio catalog image" \
  --input-image ./product.png \
  --aspect square
```

Repeat the flag for multi-image edits or composition:

```bash
OPENAI_IMAGE_API_KEY="..." \
python generate-images/scripts/generate_image.py \
  --prompt "Place the character from the first image into the second scene" \
  --input-image ./character.png \
  --input-image https://example.com/scene.jpg \
  --aspect landscape
```

When `--input-image` is present, `images` mode calls `/v1/images/edits`; `responses` mode sends each reference image as a Responses `input_image` block. `auto` mode tries `images` first and falls back to `responses` for endpoint-unsupported errors.

Successful edit responses include the normal JSON fields plus:

```json
{
  "input_images": 1,
  "mode_used": "edit"
}
```

## Configuration Reference

| Env var | Default | Purpose |
| --- | --- | --- |
| `OPENAI_IMAGE_API_KEY` | falls back to `OPENAI_API_KEY` | API key |
| `OPENAI_IMAGE_BASE_URL` | falls back to `OPENAI_IMAGE_API_URL`, then `https://api.openai.com/v1` | API base URL |
| `OPENAI_IMAGE_MODEL` | `gpt-image-2-medium` | Skill model tier |
| `OPENAI_IMAGE_API_MODEL` | `gpt-image-2` | Model name sent to the provider |
| `OPENAI_IMAGE_API_MODE` | `auto` | One of `images`, `responses`, `auto` |
| `OPENAI_IMAGE_RESPONSES_MODEL` | `gpt-5.4` | Host model used for Responses `image_generation` |
| `GENERATE_IMAGES_OUTPUT_DIR` | falls back to `IMAGE_OUTPUT_DIR`, then `/tmp/generate-images-cache` | Where to save images |

CLI flags override env vars. Run `python scripts/generate_image.py --help` for the full list.

Reference images are intentionally CLI-only: use the repeatable `--input-image` flag instead of storing image paths or URLs in environment variables.

### Skill model tiers → OpenAI quality

| Skill model | API quality |
| --- | --- |
| `gpt-image-2-low` | `low` |
| `gpt-image-2-medium` | `medium` |
| `gpt-image-2-high` | `high` |

### Why `OPENAI_IMAGE_MODEL` and `OPENAI_IMAGE_API_MODEL` are separate

These two variables look similar but live at different layers:

- `OPENAI_IMAGE_MODEL` is the **skill-level tier** (`gpt-image-2-low|medium|high`). The script reads it locally to derive the `quality` field.
- `OPENAI_IMAGE_API_MODEL` is the literal `model` string sent in the HTTP request body to the provider.

Two common combinations:

```bash
# Canonical OpenAI: model is gpt-image-2, quality is a separate field
OPENAI_IMAGE_MODEL="gpt-image-2-medium"
OPENAI_IMAGE_API_MODEL="gpt-image-2"

# Proxies that bake the tier into the model name and ignore quality
OPENAI_IMAGE_MODEL="gpt-image-2-medium"
OPENAI_IMAGE_API_MODEL="gpt-image-2-medium"
```

The earlier *Direct CLI* example uses the second form because it targets a proxy.

### Endpoint troubleshooting

If `/v1/models` lists a model but generation fails with `endpoint not supported`, switch `OPENAI_IMAGE_API_MODE` from `images` to `responses`.

## Installing From a GitHub URL (Agent Workflow)

When an agent is handed only a GitHub URL and asked to install this skill, follow these steps. This section is self-contained — you do not need to read any other file to install correctly.

### 1. Resolve the URL to the skill directory

Inspect the repository contents and pick one of these cases:

- URL points at a repo root that **contains `SKILL.md` directly** → install the repo root, naming it `generate-images` at the destination.
- URL points at a repo that **contains `generate-images/SKILL.md`** → install the `generate-images/` subdirectory. **This repo follows this case.**
- Neither is true → search the repo for the directory whose `SKILL.md` frontmatter has `name: generate-images` and install that directory.

### 2. Decide the destination skills directory

Prefer the current runtime's documented user skills directory:

| Runtime | Skills directory |
| --- | --- |
| Claude Code | `~/.claude/skills/` |
| Codex CLI | `~/.codex/skills/` |
| Cursor | `~/.cursor/skills/` |

If the runtime exposes a configured skills directory via env var or settings file, use that instead. **If you cannot determine the destination confidently, ask the user before copying anything — do not guess.**

### 3. Back up any existing install

If `<SKILLS_DIR>/generate-images` already exists, rename it (e.g. append a timestamp suffix) before copying. Never overwrite in place.

### 4. Copy the skill directory

Copy the resolved source directory to `<SKILLS_DIR>/generate-images`, preserving relative paths:

```text
<SKILLS_DIR>/generate-images/SKILL.md
<SKILLS_DIR>/generate-images/agents/openai.yaml
<SKILLS_DIR>/generate-images/scripts/generate_image.py
```

Do **not** use a third-party installer script. Copy the files directly with the runtime's standard tools.

### 5. Validate `SKILL.md`

Open the installed `SKILL.md` and confirm:

- It starts with YAML frontmatter (a `---` fenced block at the top of the file).
- The frontmatter includes `name: generate-images`.
- The frontmatter includes a non-empty `description`.

### 6. Make the helper script executable

```bash
chmod +x "<SKILLS_DIR>/generate-images/scripts/generate_image.py"
```

### 7. Report back and reload

Tell the user the installed path and ask them to restart or reload the agent runtime so it picks up the new skill.

Optional smoke test (does **not** require an API key):

```bash
python "<SKILLS_DIR>/generate-images/scripts/generate_image.py" --help
```

Do not run a real image generation request unless the user explicitly provides a temporary API key and asks you to test it.

### Hard rules

- **Never write API keys, tokens, or secrets to any file** — not into `SKILL.md`, not into a wrapper script, not into a `.env` checked into the repo.
- **Never use a generic skill installer script** — copy files directly so the user can audit what landed where.
- **Always preserve internal paths** (`agents/`, `scripts/`).
- **Always back up before replacing** an existing install.
- **Always ask** when the destination skills directory is ambiguous.

A reusable prompt that codifies these rules is also available at [`install-generate-images-skill-prompt.md`](./install-generate-images-skill-prompt.md) if you'd like to delegate to another agent.

## Security

- Never commit API keys. Pass them through environment variables for a single command, or rely on your shell/login config.
- The bundled script does not log keys and writes only the generated image to disk.
- Remote reference images are downloaded into memory for the request. The script does not save reference-image copies.

## License

See repository metadata.
