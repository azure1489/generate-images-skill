# 图生图扩展设计（Image-to-Image）

- 状态：已设计，待实现
- 日期：2026-05-28
- 范围：`generate-images/scripts/generate_image.py` + `generate-images/SKILL.md` + `README.md`
- 目标：在现有「文字 → 图」基础上新增「文字 + 参考图 → 图」能力，同时保持现有调用方式与契约不变。

## 1. 背景

当前 `generate_image.py` 只支持纯文本生图，两条路径：

- `images` 模式 → `POST {base}/v1/images/generations`
- `responses` 模式 → `POST {base}/v1/responses`（用 `image_generation` 工具）

用户的真实场景包含「拿一张/几张已有图 + 一段文字 → 输出新图」（风格迁移、合成、扩图、参考构图等）。目前没有任何参数能传入参考图，需要扩展。

## 2. 目标与非目标

### 2.1 目标

- 同一脚本通过新增 `--input-image` 即可进入「编辑」分支，未传时行为完全不变。
- 输入图支持三种来源：本地文件路径、`http(s)://` URL、`data:` URL（含纯 base64 的常见写法）。
- 支持多张参考图（同一参数重复传）。
- `images` 与 `responses` 两种 API 模式都覆盖；`auto` 模式的失败回退逻辑沿用。
- 保持 stdlib-only，不引入第三方依赖。
- 不写密钥、不写参考图副本到磁盘以外的位置（远程 URL 下载只保留在内存中）。

### 2.2 非目标（YAGNI）

- ❌ `mask` / inpainting 局部蒙版。
- ❌ 自动 resize、格式转换、压缩。字节直接透传，让 API 报错时把错误一并透传给用户。
- ❌ 多张输出图（仍固定 `n=1`）。
- ❌ 远程 URL 缓存或去重；每次调用现下。
- ❌ 把参考图加密、签名、上传到第三方对象存储。

## 3. CLI 表面

新增一个参数：

```text
--input-image PATH_OR_URL_OR_DATAURL
    Reference image for image-to-image. Can be repeated to pass multiple
    images. Sources: local file path, http(s) URL, or data: URL.
```

`argparse` 配置：

```python
parser.add_argument(
    "--input-image",
    action="append",
    default=[],
    metavar="SRC",
    help="Reference image (local path, http(s) URL, or data: URL). Repeat for multiple.",
)
```

调用示例：

```bash
# 单图编辑
python generate_image.py \
  --prompt "make it watercolor" \
  --input-image ./photo.png \
  --aspect square

# 多图合成
python generate_image.py \
  --prompt "place the character into the second scene" \
  --input-image ./character.png \
  --input-image https://example.com/scene.jpg

# data: URL（适合 agent 直接传内存中的图）
python generate_image.py \
  --prompt "stylize as 80s anime" \
  --input-image 'data:image/png;base64,iVBORw0KGgoAAA...'
```

未传 `--input-image` 时，分支与代码路径与现状完全一致（包括 JSON 输出字段），保证向后兼容。

## 4. 路由

```text
args.input_image == []
  └─ generate 分支（现状）
args.input_image != []
  ├─ images   → _edit_images_endpoint(...)
  ├─ responses→ _edit_responses_endpoint(...)
  └─ auto     → 先 images，遇 _looks_like_endpoint_unsupported 回退 responses
```

`auto` 回退条件复用现有 `_looks_like_endpoint_unsupported` 判定，不为编辑分支新增独立启发式。

## 5. 输入解析（共享）

新增内部函数：

```python
def _resolve_input_image(spec: str) -> Tuple[bytes, str, str]:
    """Return (raw_bytes, mime, filename) for one --input-image spec.

    Raises ImageGenError on any failure.
    """
```

行为：

1. `spec.startswith("data:")`
   - 解析 `data:<mime>;base64,<payload>`；不带 `;base64` 视为错误（不支持 URL-encoded data）。
   - `mime` 必须以 `image/` 开头，否则报错。
   - `filename` 设为 `inline.<ext>`，`ext` 由 mime 子类型推出（`png|jpg|jpeg|webp|gif`），未知子类型默认 `bin`。
2. `spec.startswith("http://")` 或 `https://`
   - `urlopen(..., timeout=60)` 下载到内存（无大小上限——透传给后续 API；API 报 413 / payload too large 时错误也会被透传）。
   - `mime` 优先取响应头 `Content-Type` 第一个值；为空或不是 `image/*` 时按字节头嗅探；再不行报错。
   - `filename` 取 URL path 的 basename；为空时回退 `remote.<ext>`。
3. 其它视为本地路径
   - `Path(spec).expanduser()`；不存在或不是常规文件 → 报错。
   - 读字节，按字节头嗅探 mime；嗅探失败再按文件后缀；都失败报错。
   - `filename` 取 basename。

字节头嗅探（仅这几种，覆盖绝大部分用例）：

| 前缀（hex）              | mime         |
| ------------------------ | ------------ |
| `89 50 4E 47 0D 0A 1A 0A`| `image/png`  |
| `FF D8 FF`               | `image/jpeg` |
| `52 49 46 46 ?? ?? ?? ?? 57 45 42 50` | `image/webp` |
| `47 49 46 38 (37\|39) 61`| `image/gif`  |

未列出的格式按文件后缀回退映射，仅这一张表：

| 后缀（小写）         | mime           |
| -------------------- | -------------- |
| `.heic` / `.heif`    | `image/heic`   |
| `.bmp`               | `image/bmp`    |
| `.tif` / `.tiff`     | `image/tiff`   |

仍无法判定 → `ImageGenError("unsupported image type: <spec>")`。不做更激进的兜底（不假设 `application/octet-stream`），避免上游 API 收到一个无法识别的 mime 反而给出更模糊的错误。

## 6. Images 模式：`_edit_images_endpoint`

请求：`POST {base}/v1/images/edits`，`Content-Type: multipart/form-data; boundary=...`。

字段：

| 字段     | 值                                |
| -------- | --------------------------------- |
| `model`  | `args.api_model`                  |
| `prompt` | `args.prompt`                     |
| `size`   | `SIZES[args.aspect]`              |
| `n`      | `1`                               |
| `quality`| `MODELS[args.model]["quality"]`   |
| `image`  | 重复 N 次，每次一张图的 multipart file part（OpenAI 兼容写法；多数代理也按数组解析） |

multipart 实现要点（stdlib 手搓）：

- boundary = `"----generate-images-skill-" + uuid.uuid4().hex`。
- 字段 part 形如：
  ```text
  --<boundary>\r\n
  Content-Disposition: form-data; name="<key>"\r\n
  \r\n
  <value>\r\n
  ```
- 文件 part 形如：
  ```text
  --<boundary>\r\n
  Content-Disposition: form-data; name="image"; filename="<fname>"\r\n
  Content-Type: <mime>\r\n
  \r\n
  <bytes>\r\n
  ```
- 结尾：`--<boundary>--\r\n`。
- 直接以 `bytes` 拼接（不用 `email.mime`，避免它对 binary 的 base64 包裹）。

发送：需要扩展 `_request_json` 或新增一个 `_request_bytes`，因为现有 `_request_json` 强制 `Content-Type: application/json` 并 JSON 序列化 payload。最小侵入做法：新增内部 `_request_multipart(method, url, *, api_key, body, boundary, ...)`，复用错误处理（同样抛 `ImageGenError`，同样保留响应 body）。

响应解析复用现有 `b64_json` / `url` 分支（与 `_generate_images_endpoint` 一致）。返回的 dict 额外带：

```python
{
  "image": "...",
  "image_source": "b64_json" | "url" | "url_download",
  "mode_used": "edit",
}
```

## 7. Responses 模式：`_edit_responses_endpoint`

请求路径、`tools`、`tool_choice`、SSE 解析全部沿用 `_generate_responses_endpoint`。唯一区别是 user message 的 `content` 数组里在文本前追加 N 个 `input_image` 块：

```python
content = []
for img in input_images:  # 已经 _resolve_input_image 过
    raw_b64 = base64.b64encode(img.raw).decode("ascii")
    content.append({
        "type": "input_image",
        "image_url": f"data:{img.mime};base64,{raw_b64}",
    })
content.append({"type": "input_text", "text": prompt})
```

注意：

- 即便输入是 http URL，也统一转成 data URL 再发。原因：避免上游服务端反向拉取我们的来源 URL 失败（很多代理出口受限）；保证一次调用语义自洽。代价是 base64 膨胀 ~33%，可接受。
- `tools[0].input_image_mask` 不设；`partial_images` 维持现状 1。
- `instructions` 字段补一句关于「参考给定图」的提示，但不主导：
  ```
  When the user supplies reference images alongside the prompt, treat them
  as authoritative source material for the image_generation tool call.
  ```

## 8. main() 改动

最小集：

```python
input_images = [_resolve_input_image(s) for s in args.input_image]
editing = bool(input_images)

for mode in modes:
    if mode == "images":
        fn = _edit_images_endpoint if editing else _generate_images_endpoint
    else:
        fn = _edit_responses_endpoint if editing else _generate_responses_endpoint
    generated = fn(..., input_images=input_images) if editing else fn(...)
```

成功 JSON 输出新增：

```json
{
  "input_images": <int, count>,
  "mode_used": "edit"   // 或保持现状不输出该字段，向后兼容
}
```

实现选择：仅在 `editing == True` 时输出这两个字段，避免破坏现有调用方的 JSON schema 期望。

## 9. 错误处理

- `_resolve_input_image` 任一失败 → 立即在 main 入口报错并退出（`exit_code=2`），不进入 API 调用，避免无谓消耗 API quota。错误 JSON：
  ```json
  {
    "success": false,
    "error_type": "invalid_input_image",
    "error": "...",
    "input_image": "<spec that failed>"
  }
  ```
- 远程 URL 下载超时 / 4xx / 5xx → 归入上面这一类。
- multipart 上传 API 返回非 2xx → 与现状一样抛 `ImageGenError`，落到 `errors` 列表，`auto` 模式按既有规则决定要不要回退。

## 10. 测试与验证（人工，无单测框架）

- 烟雾测试（不需要真 API key）：
  ```bash
  python generate_image.py --help | grep -- '--input-image'
  ```
- 干跑解析路径：可以临时在脚本里加一行 `print(input_images)` 验证，不入 commit。
- 真实调用：用户已有 OpenAI 兼容 endpoint，本地一张 PNG 跑通；多图、URL、data: 各跑一次。
- 兼容性回归：跑一次不带 `--input-image` 的原 prompt，确认 JSON 输出字段一字不差。

## 11. 文档变更

### SKILL.md

在「Workflow」之后新增一节：

```markdown
## Image-to-Image

Pass one or more reference images with `--input-image`. Sources: local file
path, http(s) URL, or `data:` URL. Repeat the flag for multiple images.

Example:

    python "$SKILL_DIR/scripts/generate_image.py" \
      --prompt "Turn this into a watercolor postcard" \
      --input-image ./photo.png \
      --aspect square
```

并在「Workflow」清单里加一句：「若用户提供了参考图，传 `--input-image`；可重复多次。」

### README.md

- 「Features」补一行：`- Image-to-image editing (text + reference image[s]) via the same script.`
- 「Usage / Direct CLI」补 1-2 个示例（与 CLI 表面章节一致）。
- 「Configuration Reference」表格无新增环境变量（图生图只走 CLI flag，故意不为它新增 env 以减少表面积）。

## 12. 兼容性 / 回退

- 未传 `--input-image`：旧调用方零感知。
- 旧的 `auto` 回退路径继续工作：编辑分支与生成分支共用 `_looks_like_endpoint_unsupported` 判定。
- 若后续要加 mask，只需在 `_edit_images_endpoint` 加一个文件 part、CLI 加 `--mask`，不影响本设计。

## 13. 实现切片建议（留给 writing-plans）

1. `_resolve_input_image` + 字节头嗅探辅助函数。
2. multipart writer + `_request_multipart`。
3. `_edit_images_endpoint`。
4. `_edit_responses_endpoint`。
5. `main()` 路由与 JSON 输出字段。
6. SKILL.md + README.md 文案。
7. 手工烟雾测试 + 真实 API 跑通。

每一片独立可验证，建议按顺序执行。
