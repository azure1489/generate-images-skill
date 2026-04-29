# Agent Prompt: Install `generate-images` Skill From GitHub

Use this Markdown prompt with another agent when you want it to install the `generate-images` skill from a GitHub address. Replace `<PASTE_GITHUB_URL_HERE>` before sending.

````markdown
You are installing an agent skill from GitHub.

GitHub skill URL:
<PASTE_GITHUB_URL_HERE>

Goal:
Install the `generate-images` skill into the current agent runtime's skills directory so it can be used after the agent/runtime restarts or reloads skills.

Rules:
- Do not use a skill installer script or helper installer.
- Do not store API keys, tokens, or secrets in any file.
- Only install the skill directory that contains `SKILL.md`.
- Preserve the skill's internal files and relative paths.
- If the destination already exists, back it up before replacing it.
- Use this runtime's standard user skills directory. If you do not know that directory, ask the user where skills should be installed before copying files.

Expected source layout:

```text
generate-images/
├── SKILL.md
├── agents/openai.yaml
└── scripts/generate_image.py
```

Install steps:

1. Resolve the GitHub URL to the skill directory.
   - If the URL points to a repo root and that root contains `SKILL.md`, install the repo root as `generate-images`.
   - If the URL points to a repo containing `generate-images/SKILL.md`, install the `generate-images` subdirectory.
   - If neither is true, inspect the repo and find the directory containing the intended `SKILL.md`.

2. Decide the destination skills directory.
   - Prefer the current agent runtime's documented user skills directory.
   - If the runtime exposes a configured skills directory through an environment variable or settings file, use that.
   - If the destination cannot be determined confidently, ask the user for the skills directory path.

3. Copy the skill directory to:

```text
<SKILLS_DIR>/generate-images
```

4. Verify the installed files exist:

```text
<SKILLS_DIR>/generate-images/SKILL.md
<SKILLS_DIR>/generate-images/agents/openai.yaml
<SKILLS_DIR>/generate-images/scripts/generate_image.py
```

5. Validate `SKILL.md` manually:
   - It must start with YAML frontmatter.
   - Frontmatter must include `name: generate-images`.
   - Frontmatter must include a non-empty `description`.

6. Make the helper script executable if the filesystem supports it:

```bash
chmod +x "<SKILLS_DIR>/generate-images/scripts/generate_image.py"
```

7. Report the installed path and tell the user to restart or reload the agent runtime so it can discover the new skill.

Optional smoke test:

```bash
python "<SKILLS_DIR>/generate-images/scripts/generate_image.py" --help
```

Do not run a real image generation request unless the user explicitly provides a temporary API key and asks you to test it.
````

## Short Version

````markdown
Install this agent skill from GitHub without using an installer script:

<PASTE_GITHUB_URL_HERE>

Find the directory containing `SKILL.md` for `generate-images`, copy that directory to this runtime's user skills directory as `generate-images`, preserve `agents/openai.yaml` and `scripts/generate_image.py`, verify `SKILL.md` has `name: generate-images`, then tell me to restart or reload the agent runtime.

If you do not know this runtime's skills directory, ask me for the destination path before copying files. Do not write any API key or secret to disk.
````
