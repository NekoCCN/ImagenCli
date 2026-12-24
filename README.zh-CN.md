# Imagen

<p align="center"><img src="assets/imagen-title-catgirl.png" alt="Imagen 项目插画" width="240"></p>

**在终端生成、编辑或离线处理图片。你和编程助手可以通过 CLI 和 TUI 接续同一个会话。**

<!-- README-I18N:START -->
[English](README.md) · **中文**
<!-- README-I18N:END -->

[安装](#安装) · [快速开始](#快速开始) · [TUI 与 CLI](#tui-与-cli-对照) · [常见问题](#常见问题) · [版本更新](#新更新)

| 想做什么 | 从这里开始 |
| --- | --- |
| 转格式或压缩文件 | [图片缩放、透明通道映射、动图转换和视频剪辑](#图片转格式压缩与缩放) |
| 处理已有文件 | [本地处理](#本地后处理) · [超分与修复](#可选超分) · [抠图](#本地抠图) · [水印移除](#水印移除) |
| 创建图片 | [配置端点](#配置端点) · [生成与编辑](#生成与编辑) · [批量请求](#批量请求) |
| 接着上次的工作 | [会话与已保存图片](#会话轮次与产物) · [查看任务](#任务) |
| 自动化处理 | [Agent skills](#agent-skills) · [Agent 接口](#机器接口) |
| 使用远程 GPU | [连接 worker](#远程-gpu-端点) · [部署到 Modal 或 Salad](#部署-workermodal-或-salad) |

> [!NOTE]
> Imagen 在本机完成图像工作流程。生成与编辑会把提示词和必要图片发送到你配置的端点，费用由该端点决定。本地后处理仍处于实验阶段；模型运行时与权重是独立的可选下载。

## 安装

需要 **Python 3.12+**。使用 TUI 和本地处理时，安装两个 extras。最后一条命令会打开工作台，想先试[离线文件示例](#快速开始)可以跳过它：

```bash
uv tool install "imagen-cli[tui,postprocess]"
imagen --version
imagen tui
```

也可以使用 pipx：

```bash
pipx install "imagen-cli[tui,postprocess]"
```

`tui` 安装 Textual，`postprocess` 安装本地处理依赖。只用基础 CLI 可省略 extras；这两个 extra 均不会安装模型运行时或权重。

<details>
<summary>更新已有安装</summary>

先检查更新，再明确调用管理当前安装的工具升级：

```bash
imagen update
imagen update --install
```

自动升级识别 `uv tool` 和 pipx。源码工作区或普通 pip 安装会得到手动升级指引，不自动安装。

</details>

<details>
<summary>从源码工作区运行</summary>

```bash
uv sync --extra tui --extra postprocess
uv run --no-sync imagen tui
```

也可在已有虚拟环境中安装当前源码：

```bash
python -m pip install '.[tui,postprocess]'
imagen tui
```

后续 `uv sync` 仍需保留所选 extras。开发检查见[开发](#开发)。

</details>

## 快速开始

### 1. 不配置端点，先查看功能

**先离线处理一张图。** 安装 `postprocess` 后，在 `photo.png` 所在目录打开终端，确认 `out.png` 尚不存在，然后运行：

    imagen transform --file photo.png --op invert --to out.png

打开 `out.png` 就能看到反色效果，原图保持不变。这条命令不需要 API 密钥或模型权重。Imagen 可能会初始化工作区数据库，但这条命令不会把图片存进去。更多操作见[本地后处理](#本地后处理)。

**浏览工作台。**

```bash
imagen help
imagen ops
imagen schema generate
imagen tui
```

这些命令不会发送生图请求。TUI 中 `?` 查看快捷键，`v` 管理 profile，`l` 切换语言。预览已保存图片需要 truecolor 终端，也可以用外部查看器打开文件。

### 2. 配置端点并规划一张图片

以下示例假设 `http://127.0.0.1:8000/v1` 上**已有运行中的** OpenAI-compatible Images 端点。请把 URL 和默认模型替换成端点实际支持的值；Imagen 不会启动服务器。Google 协议配置见 [Gemini 原生接口](#gemini-原生接口)。使用 NovelAI 时，请先看[端点配置与 Vibe 审批](#novelai-兼容接口已测试)。

通过环境变量提供密钥，profile 只保存引用，不保存这段命令中的密钥值：

```bash
imagen profile set local \
  --provider openai \
  --family images \
  --base-url http://127.0.0.1:8000/v1 \
  --model-default gpt-image-2.5-sunburst \
  --credential-ref env:IMAGEN_API_KEY

imagen session create sketchbook --agent
```

执行前安全设置 `IMAGEN_API_KEY`。把返回的会话 ID 写入 `request.json`：

```json
{
  "schema_version": 1,
  "operation": "generate",
  "session": "ses_REPLACE_WITH_RETURNED_ID",
  "profile": "local",
  "prompt": "A concise cel-shaded illustration with a solid background",
  "count": 1
}
```

`generate` 和 `edit` 默认立即执行，可能产生费用。下面的示例只做离线预览：

```bash
imagen generate --input-json request.json --dry-run --agent
```

要生成图片，去掉 `--dry-run` 执行一次。如果希望单独批准，请改用[仅规划模式](#核对计划)。`--async` 表示明确入队。`batch submit` 需要先获整批授权，再加 `--yes`。

## 可以做什么

在终端中浏览和处理图片，也可以让 coding agent 通过结构化 JSON 命令操作同一工作区。两种界面使用相同的会话、计划、任务和已保存产物，你和 agent 可以查看并接续彼此的工作。

连接 OpenAI-compatible Images、Gemini 原生 `generateContent` 或 NovelAI 兼容 `generate_image` 端点，完成生成与编辑。

本地变换、修复、超分和抠图可用 `--file` 读取图片，结果另存为新文件，原图不变。加 `--store` 才会把结果存入工作区。`compare --file a.png --second-file b.png` 只返回比较指标。制作联系表时，每张输入图都要单独指定 `--files`，例如 `sheet --files a.png --files b.png --to sheet.png`。

- **人和 agent 接续工作**：在 TUI 中审阅，通过 CLI/JSON 自动化，从任一界面恢复同一会话。
- **选择执行时机**：默认直接执行，`--dry-run` 离线预览，`--plan-only` 留待单独批准。结果未知时不会自动重试。
- **集中管理图像工作**：浏览、分支、导出、比较已保存产物，生成联系表，并保留来源信息。
- **本地处理图片**：普通变换与模型处理使用独立页面；模型页用于恢复和超分，大图超预算先询问。这些操作使用 `--file` 时，只有加 `--store` 才会把结果存入工作区数据库。
- **按明确边界移除水印**：先检查，保留原图，并在运行前确认管线许可与任何图片上传。
- **按明确边界自动化**：用 JSON Schema 发现命令，使用随包 agent skills，执行已授权的批量请求或本地后台任务。

帮助、错误和 TUI 支持英文与简体中文；JSON 键、状态名和命令标识不随语言变化。

<p align="center"><img src="assets/screenshots-0.1.10/imagen-tui-zh-CN.png" alt="Imagen TUI 工作区：已保存的会话与图片预览" width="960"></p>

*本地示例图来自项目插画。截图于 2026-10-28 从实际 CLI 与无头 TUI 导出（v0.1.10），未调用生成端点。*

## 工作方式

```text
generate / edit   → 执行 → 任务与产物 → 后处理、比较或拼图
  --dry-run       → 离线预览
  --plan-only     → 审阅 → 批准 → 执行
  --async         → 入队 → worker
```

**会话**（session）组织创建尝试（**turn**）与已保存图片（**artifact**）。**计划**（plan）冻结请求及摘要供审阅，**任务**（job）记录执行。这些记录保存在本地工作区，TUI 和 CLI 读取同一份记录。

## TUI 与 CLI 对照

独立页面覆盖日常图像工作。`:` 打开命令面板；没有独立页面的 CLI 工作流，也可在命令面板支持的范围内调用。

工作台提供导入、另存按钮。“更多”（或 `F10`）可打开其余操作，包括缓存清理、导出、删除图片和帮助；窄终端会把编辑、处理等按钮收进此菜单。表单中 Tab / Shift+Tab 切换字段，Enter 操作当前控件；点击提交按钮或按 Ctrl+Enter 才提交整页。确认框默认选择“否”。

| 任务 | TUI | CLI |
| --- | --- | --- |
| 浏览会话与图片 | 会话列表、预览、`[` / `]` | `session list`、`session show`、`asset show` |
| 生成／编辑 | `g` / `m` | `generate`、`edit` |
| 批准／执行／重试计划 | 计划页：`a`、`enter`、`r` | `plan approve`、`plan execute`、`plan retry` |
| 后处理 | `t` 选输入与输出，`L` 编排，`M` 添加模型，`P` 调参 | `ops`、`transform`、`image batch`、`compare`、`sheet` |
| 模型恢复／超分 | `u` → 选输入（本机 / 库）→ 选输出位置 → 进入模型工作台；`s` 管理运行时与权重 | `superres run`、`superres models`、`superres install`、`superres fetch`、`superres benchmark`、`superres doctor` |
| 本地抠图／透明底 | 变换页预设；`s` 列出对应模型 | `matting run`、`matting models`、`matting install`、`matting fetch`、`matting doctor`、`transform --preset '抠图贴纸 (Cutout Sticker)'` |
| 水印检查／移除 | 命令面板；无独立页面 | `watermark identify`、`watermark metadata`、`watermark visible`、`watermark erase`、`watermark invisible`、`watermark all`、`watermark classify`、`watermark resample`、`watermark batch`、`watermark video ...`、`watermark status` |
| 远程 GPU 任务 | 命令面板；产物模型处理 → 执行 | `remote ...`、`superres run` / `matting run` / `watermark ... --remote NAME` |
| 打开图片／目录 | `o` / `O` | `asset open [--folder]` |
| 打开本机文件／另存副本 | `i` → 选文件 → 将原图复制到当前会话或选择操作；`S` 另存副本 | 明确导入原图用 `session import-image`，另存用 `asset save` |
| 分支／导出／删除会话 | `f`、`e`、`x` | `session fork`、`session export`、`session delete` |
| 删除图片 | `d` | `session remove-artifact`、`asset delete` |
| Profile 与端点模型 | `v` | `profile ...`、`models ...`、`providers` |
| 缓存审计／回收 | `c` | `cache audit`、`cache purge` |
| Agent 技能 | 更多操作 → Agent 技能；选择范围和目标目录 | `skills ...` |
| 任务／批量／worker | 命令面板（`batch submit` 派发前先确认）；无独立页面 | `job ...`、`batch ...`、`worker ...` |
| 帮助／语言 | `?`、`l` | `help`、`schema`、`--zh`、`--en`、`language` |

<details>
<summary>CLI 帮助截图</summary>

<p align="center"><img src="assets/screenshots-0.1.10/imagen-cli-zh-CN.png" alt="Imagen CLI 命令帮助" width="960"></p>

`generate` 的命令帮助。当前参数以 `help`、`schema` 输出为准。

</details>

## 配置端点

Profile 保存端点、默认模型与凭据引用。当前版本可执行 **OpenAI Images**（`openai` / `images`）、**Gemini 原生接口**（`gemini` / `generate_content`）与 **NovelAI 兼容接口**（`novelai` / `generate_image`）；其他适配器定义尚未接入本版本的执行路线，规划阶段会拒绝。具体模型是否可用、哪些参数生效，仍由配置的端点决定。

```bash
imagen profile set local \
  --provider openai \
  --family images \
  --base-url http://127.0.0.1:8000/v1 \
  --model-default gpt-image-2.5-sunburst \
  --credential-ref env:IMAGEN_API_KEY

imagen profile list
imagen profile show local
imagen models use local --id another-model
```

凭据引用：

- `env:NAME` 读取环境变量。
- `keyring:SERVICE` 读取操作系统 keyring。
- `private:NAME` 读取工作区内的 Imagen 私有存储。

把密钥文件导入私有存储且不回显：

```bash
imagen profile secret local --key-file ./key.txt
```

不要把凭据写进命令参数、请求文件或会话导出。

模型按 profile 声明：

```bash
imagen models refresh --profile local   # 从端点拉取
imagen models add --profile local --id model-id
imagen models list --profile local
imagen models use local --id model-id   # 设为 profile 默认
```

TUI 中按 `v` 管理 profile。协议、官方端点、模型目录路径和模型均以选择为主，选择 **自定义 / 手动输入** 后才展开输入框；已有自定义值会保留。生成和编辑表单可以选择已保存的 profile 及其模型。

<p align="center"><img src="assets/screenshots-0.1.10/imagen-tui-providers-zh-CN.png" alt="端点面板列出一个本地 profile" width="960"></p>

### 图片尺寸与质量

各路线使用各自的几何字段：

| 路线 | 请求字段 | 示例 |
| --- | --- | --- |
| OpenAI Images | `size`；质量放在 `provider_params.quality` | `"size": "1536x1024"`、`"provider_params": {"quality": "high"}` |
| Gemini 原生接口 | `aspect_ratio`、`image_size`；不接受 `size` | `"aspect_ratio": "16:9"`、`"image_size": "2K"` |

在创建 JSON 中把这些字段与 `prompt`、`count` 并列填写。支持的尺寸和质量取值随模型变化；Gemini 每请求只接受一张图片，档位中的 `K` 必须大写。不支持的参数在规划阶段拒绝。字段说明见 `imagen schema generate`，实际可用性以端点文档为准。

### Gemini 原生接口

Gemini 原生请求使用 `gemini` / `generate_content`，不是 OpenAI Images 协议：

```bash
export GEMINI_API_KEY='your-api-key'
imagen profile set gemini \
  --provider gemini \
  --family generate_content \
  --base-url https://generativelanguage.googleapis.com/v1beta \
  --models-path /v1beta/models \
  --model-default gemini-3.1-flash-image \
  --credential-ref env:GEMINI_API_KEY

imagen models refresh gemini --send-credential
```

支持以 `/v1beta` 结尾的自定义 HTTPS 网关；明文 HTTP 仅限受支持的 loopback 网关地址。适配器通过 `x-goog-api-key` 认证，使用 `models/{model}:generateContent` 生图和编辑图片。也接受 `nano-banana-2` 网关模型别名及带供应商前缀的 ID，但实际可用性由网关决定。原生续接上下文保存在私有存储，可供后续编辑恢复；当前 Gemini 适配器不支持 mask。

`--models-path` 与生成协议独立。CLI/TUI 新建配置默认 `/v1/models`；Google 原生目录需显式指定上面的 `/v1beta/models`。网关即使使用 `/v1beta` 生成，也可能使用 `/v1/models` 查询目录。路径相对于同源根地址：`https://gateway.example/v1beta` 加 `/v1/models` 得到 `https://gateway.example/v1/models`，不是拼接到 `/v1beta` 后。禁止填写跨主机完整 URL、query 或 fragment。缺少此字段的旧配置保留原来的 `base_url + /models` 行为。

Gemini 目录优先解析 `models[].name`，只有不存在 `models` 字段时才兼容 `data[].id`；原生空列表不会被覆盖。Imagen 不会自动探测其他路径，也不会重试生成请求。目录只列出模型 ID，能否生图需向端点或其文档确认。

在[生成与编辑](#生成与编辑)的 JSON 请求中使用 `"profile": "gemini"` 即可。CLI 查询目录只有加 `--send-credential` 才发送凭据；TUI 的获取列表按钮会明确向配置端点发送所选凭据。

### NovelAI 兼容接口（已测试）

离线测试覆盖 CLI、TUI、请求格式和参考图流程。执行前请核对所选端点是否支持目标模型。

`novelai / generate_image` 支持文生图、单图 img2img、Vibe 灵感参考和精确角色／角色与风格参考。
模型能力需明确声明，不能根据模型名推断；不会自动添加标签或负面提示词、替换模型／采样器，或静默修正无效参数。

```bash
imagen profile set novelai --provider novelai --family generate_image --base-url https://images.example.test/prefix --model-default USER_SELECTED_MODEL --credential-ref env:IMAGEN_API_KEY
imagen schema generate
imagen schema vibe plan
```

配置与 schema 查看均为离线操作。填写 HTTPS API 根地址，而非完整操作 URL：
`/prefix` 会追加为 `/prefix/ai/generate-image` 或 `/prefix/ai/encode-vibe`。
凭证保存在引用的环境变量中。默认使用 Bearer，`novelai_options.auth_mode: "x-api-key"`
可切换为 X-API-Key，不会同时发送两种认证。模型发现需显式配置目录路径，
不会携带凭证自动探测、切换主机或自动重试。

img2img 的主输入 `inputs` 必须恰好一张、无蒙版，并显式设置 strength/noise。
有序的 `references` 与对齐的 `reference_options` 用于 Vibe 或精确参考，角色不能互换，也不能混用。
精确参考会记录确定性的缩放与填边变换。当前版本的 NovelAI 每次仅支持一张图（`count: 1`）。
尺寸可用顶层 `size`，也可在 `provider_params` 中同时指定 `width` 和 `height`，两种写法不能混用。

编码 Vibe 需单独批准：先 `vibe plan`，审阅后再 `vibe execute --digest`。
编码可能单独收费，价格未知；status 仅查看状态。缓存仅在端点／配置身份、源图哈希、
模型与提取设置完全匹配时复用。编码字节保留在本地私有缓存，不作为可移植资源导出。
raw 模式仅用于明确说明支持原始参考图的服务。编码授权仅用于准备参考图。普通生成请求默认立即执行。

Vibe 编码默认使用官方 JSON 契约：base64 `image`、`model`、`information_extracted`，
接收包括 HTTP 201 在内的二进制响应。若网关文档要求 multipart，可在 profile set JSON、
profile add TOML 或 TUI 配置编辑器中显式设置 `novelai_options.vibe_encoding_transport: "multipart"`。
该模式发送一个名为 `image` 的已校验图片文件及检测到的 MIME 类型，
并以普通表单字段发送 `model` 与 `information_extracted`。生成仍用 JSON，
不支持仅接受 multipart 生成请求的服务；不会按主机名推断或自动回退。
更改传输方式后需重新准备并批准，不能复用原批准与编码缓存；默认 JSON 的旧标识无需迁移。

请检查实际返回数量与种子元数据。结果未知时可能已经收费，队列恢复不会自动重发或编码；
重新尝试前需审查重复收费风险。不支持局部重绘、流式预览、标签建议、Director Tools 增强、
放大端点、账号／订阅管理、余额查询、价格表或自动成本优化。未进行实际或付费服务验证。

参见[完整 CLI 流程与 JSON 示例](src/imagen_cli/bundled_skills/imagen/references/novelai.md)。
TUI 使用相同的类型校验，并单独提供准备计划、执行与状态命令。

## 生成与编辑

多张图配一条提示词，只需一次请求。TUI 按 `g` 写提示词，直接粘贴图片路径，或按 `F6` 粘贴剪贴板里的图片。也可以从「本机」和「库」添加，用 `Ctrl+↑↓` 调整顺序，`Del` 移除。带图时自动转为编辑。`m` 可从当前选中的图开始。`count` 是输出张数。

多个独立的供应商请求用[批量请求](#批量请求)，每个子项用不同会话，逐项预览再授权。要在本机逐张处理，用 `image batch` 跑流水线，或用 `image export --directory` 转格式。只想拼成一张预览图，用 `sheet`。

### 两张图，一次编辑

假设已有 `poster` 会话和 `studio` OpenAI 配置。直接写提示词，按顺序附上图片，路径有空格时加引号。示例只做预览，实际编辑时去掉 `--dry-run` 执行一次：

```bash
imagen edit --session poster --profile studio --model gpt-image-2 \
  --prompt '把图 1 的主体放到图 2 的背景上。' \
  --input 'first image.png' --input background.png \
  --count 1 --dry-run --agent
```

`--input` 也接受 `file:` 和 `artifact:` 前缀。OpenAI 和 Gemini 支持 PNG、JPEG、WebP 输入。`--prompt` 的内容可能出现在命令历史和进程列表里。敏感提示词请保存在限制访问的文件中，改用 `--prompt-file prompt.txt`，也可用 `--prompt-stdin` 从标准输入读取。

给 `generate` 加上 `--input` 后，和 `edit` 一样，默认在原路由立即执行编辑。只想预览就加 `--dry-run`，可核对 `data.plan.operation`。编辑入队必须明确使用 `edit --async`。

JSON 必须写明前缀，`generate` 带主图会被拒绝。要用 JSON 预览同一请求，把下面的内容保存为 `edit.json`，运行 `imagen edit --input-json edit.json --dry-run --agent`。两种方式任选一种。

```json
{
  "schema_version": 1, "operation": "edit", "session": "poster",
  "profile": "studio", "model": "gpt-image-2",
  "prompt": "把图 1 的主体放到图 2 的背景上。",
  "inputs": ["file:first image.png", "file:background.png"], "count": 1
}
```

每项可用 `file:<路径>` 或 `artifact:art_<32 位十六进制>`。`openai/images` 最多 16 张主图。`gemini/generate_content` 的 Gemini 3 系列和 `gemini-nano-banana-2.1` 最多 14 张。`gemini-2.5-flash-image` 建议 3 张以内，非硬限制；schema 上限为 100，实际支持量以端点为准。`novelai/generate_image` 编辑只接受一张主图，参考图单独放入 `references`。超限时先确认，别擅自删图或切换路由。

### 核对计划

`--dry-run` 会离线保存计划并暂存文件。只需预览就停在这里。如果希望先审阅、再单独批准，改用 `--plan-only`：

```bash
imagen edit --input-json edit.json --plan-only --agent
```

依次核对会话、提示词、输入顺序（`data.plan.input_hashes`）、端点、模型、输出张数和费用。用返回的 ID 和摘要批准该计划，再执行一次：

```bash
imagen plan show PLAN_ID
imagen plan approve PLAN_ID --digest PLAN_DIGEST
imagen plan execute PLAN_ID
```

<p align="center"><img src="assets/screenshots-0.1.10/imagen-tui-plan-zh-CN.png" alt="计划页：批准、执行、重试与取消" width="960"></p>

这张计划在本地工作区离线生成，未批准也未执行。`a` 批准，`enter` 执行，失败后 `r` 重新生成计划。

需要遵守的规则：

- 一次执行最多发送一次创建请求。
- 批准会在执行时消耗，不能重复使用。
- 结果未知时不会自动重试，先核对任务。
- 费用未知时不会记为零。
- `plan execute` 可能产生供应商费用。
- 失败的请求可以用 `plan retry` 重建；它生成新计划，不会复用旧批准。

`--async` 会将真实任务入队。启动 worker 前，先检查整个队列并取得授权：

```bash
imagen generate --input-json request.json --async
imagen worker start
imagen worker status
imagen worker recover
```

`--wait` 会等待完成，而不是入队后立即返回。

TUI 单次提交直接执行。可选的计划页支持批准（`a`）、执行（`enter`）和重试（`r`）。

## 会话、轮次与产物

会话组织 turn 与产物。一个 turn 是一次尝试；产物是带来源信息的已保存图片。

```bash
imagen session create sketchbook --output json
imagen session list
imagen session show ses_...
imagen session resume ses_...
imagen session fork ses_... --from-turn trn_... --name variant
imagen session export ses_... --to backup.zip
imagen session import backup.zip
imagen session import-image ses_... photo.png
imagen session delete ses_... --yes
imagen session remove-artifact ses_... art_...
```

<details>
<summary>CLI 计划与会话输出</summary>

<p align="center"><img src="assets/screenshots-0.1.10/imagen-cli-plan-zh-CN.png" alt="CLI plan show 输出与批准命令" width="760"></p>

<p align="center"><img src="assets/screenshots-0.1.10/imagen-cli-session-zh-CN.png" alt="CLI session show 输出" width="760"></p>

</details>

产物可以查看、打开或删除：

```bash
imagen asset show art_...
imagen asset open art_...
imagen asset open art_... --folder
imagen asset save art_... ./copy.png
imagen asset delete art_...
imagen session remove-artifact ses_... art_...
```

无人引用的受管文件可以回收：

```bash
imagen asset gc                 # dry-run，列出未引用产物
imagen asset gc --plan DIGEST --yes
imagen cache audit
imagen cache purge --plan DIGEST --yes
```

`asset delete` 删除产物实体及本地文件；`session remove-artifact` 从会话移除图片，并在没有其他会话引用时默认回收文件。`session import-image` 把外部图片复制进会话成为新产物，不修改原文件。这是显式入库的入口；单次本地处理优先用 `--file`，不产生库内记录。`asset save` 把经过校验的副本另存到新路径，不覆盖已有文件。逻辑删除会话会释放名称以便复用；导出与导入会重映射标识，导出不包含私有凭据。

TUI 对应操作：`n` 新建会话，`f` 从当前轮次分支，`e` 导出，`x` 通过 Yes/No 确认删除，`d` 删除当前图片，`o` / `O` 打开图片或目录，`i` 打开文件后选择操作，`S` 另存副本，`c` 打开缓存清理。缓存页查看清单后点击“清理”（或按 `p`），再回答是／否。应用在删除前校验已确认的清单；清单变化就刷新并要求重新确认。清理结果和失败项留在页面上。CLI 清理仍使用 `--plan ... --yes`。

## 任务

```bash
imagen job get job_...
imagen job wait job_... --timeout 600
imagen job fetch job_...
imagen job reconcile job_...
imagen job cancel job_...
```

- `job get` 读取持久任务事实。
- `job wait` 在有界时间内观察本地状态；不轮询供应商。
- `job fetch` 从持久响应补存内联图片或安全下载结果；不会重新生成。
- `job reconcile` 核对本地 staging 并恢复图片。
- `job cancel` 停止本地观察，并在支持的本地执行场景中请求终止。

## 批量请求

先逐项预览，核对整批的上传范围和可能产生的费用。取得整批授权后，提交时必须加 `--yes`：

```bash
imagen batch submit --input-json requests.json --yes
imagen batch get bat_...
imagen batch wait bat_... --timeout 600
```

`requests.json`：

```json
{
  "concurrency": 2,
  "requests": [
    {
      "schema_version": 1,
      "operation": "generate",
      "session": "ses_first",
      "profile": "local",
      "prompt": "first prompt",
      "size": "1024x1024"
    },
    {
      "schema_version": 1,
      "operation": "generate",
      "session": "ses_second",
      "profile": "local",
      "prompt": "second prompt",
      "size": "1024x1024"
    }
  ]
}
```

每个子项必须对应不同的 session：`batch submit` 会解析每个子项的 session 引用（ID 或名称），若有两个子项解析到同一个 session ID（例如一项写 `ses_...`、另一项写该会话名称），会在规划和派发之前离线拒绝整批。子任务独立成功或失败。部分失败时不重跑整批；只对确定失败的子项重新规划。子项结果未知时，先核对该任务再决定。判断子项结果的顺序：`data.summary.state` → `job get` → `session show`（`data.turns[].publication_state`）。已保存的任务不证明 session 已发布它。若提交报错且没有批次 ID，不要假设整批未提交：先从原 session 的 turns/jobs 恢复（`session show`、`job get`），再决定下一步。

`batch submit` 本身不接受 `--dry-run`；提交前如需预览各子项，请按子项分别运行 `imagen generate --input-json child.json --dry-run`（编辑子项用 `edit`）。`--dry-run` 不会向供应商派发请求，但并非只读：它仍会把冻结计划写入工作区并暂存 `file:` 输入，不想写入当前工作区时请指定隔离的 `--workspace`。

`batch submit --yes` 会发送真实请求，不再二次询问。TUI 派发前会要求确认。

## 图片转格式、压缩与缩放

在 `imagen tui` 按 `i`（导入），先打开文件，再选择操作。打开文件不会自动入库。**本机**指磁盘上的文件，**库**只指当前会话。还没有当前会话时，先选择已有会话或手动新建，再保存到库。

CLI 不会询问保存位置。只想另存新文件，直接用 `--file` 和 `--to`，无需会话。

```bash
imagen image export --file photo.png --format webp --percent 50
imagen image export --file photo.png --to small.jpg --max-percent 50
imagen image export --file photo.png --to preview.jpg --width 1200 --quality 90 --max-bytes 200000
imagen image export --directory originals --recursive --to previews --format webp --max-edge 1600
```

第一条命令将宽高各缩至一半，在原图旁生成 `photo.imagen.webp`。第二条把文件大小限制在原文件的 50% 以内。`--max-percent` 和 `--max-bytes` 二选一，只降低编码质量。达不到目标时可缩小尺寸或提高上限。单独指定宽或高会等比缩放，`--max-edge` 只缩不放。

单张图片或单个视频要入库时，把 `--to` 换成 `--store --session SESSION_ID --format FMT`，填入当前已有会话的 ID。要读取库内素材，把 `--file PATH` 换成 `--artifact ARTIFACT_ID`。目录批量导出、PDF 和 QOI 只能写入本地。

```bash
imagen image export --file photo.png --store --session SESSION_ID --format webp
imagen image export --artifact ARTIFACT_ID --to copy.png
imagen video export --file clip.mp4 --store --session SESSION_ID --format mp4
imagen video export --artifact ARTIFACT_ID --to sample.gif
```

图片导出会自动校正方向、清除元数据。原样复制用 `asset save`。保留透明度可选 PNG 或 WebP，提取灰度蒙版用 `--alpha extract`。JPEG 和 BMP 默认铺白底。

GIF、动态 WebP 和 APNG 可用 `imagen image export --file clip.gif --animated --to clip.webp --loop 0` 转为无限循环动图。只取首帧时，把 `--animated` 和 `--loop 0` 换成 `--frame 0`。

在 TUI 的**更多**中，选**导出图片 / 批量**可调整透明通道、帧时长和文件大小；选**导出视频 / GIF**可剪辑、静音或转码。视频需要本机 `ffmpeg` 和 `ffprobe` 支持 `fd:`。例如：

```bash
imagen video export --file clip.mp4 --to preview.gif --start 0.25 --duration 1 --max-edge 480 --fps 10
imagen video export --file clip.mp4 --to small.webm --percent 50 --crf 32 --mute
```

视频可输出 MP4、M4V、MOV、MKV、WebM 和 GIF。`--crf` 越小画质越高。默认保留第一条音轨，GIF 无声。

批量导出的输入和输出目录不能重叠。Agent 加上 `--agent` 后，遇到 `partial_success` 可查看 `data.items`，只给失败项换新路径重试。更多格式和尺寸选项见[导出参考](src/imagen_cli/bundled_skills/imagen-assets/references/image-export.md)。

## 本地后处理

按 `i` 选择本机文件后，可以将原图复制到当前会话，也可以直接选择操作，无需导入。通过**更多 → 处理外部文件**也能选择操作。

在 `sheet` 表单的 `files` 栏填入逗号分隔的路径或 JSON 数组后，已保存图片的勾选列表会停用。清空 `files` 即可重新使用勾选的图片。

后处理目前仍处于实验阶段。CLI 与 TUI 使用同一份目录，每项说明都会写清计算方法、可能的变化和损失。

<p align="center"><img src="assets/screenshots-0.1.10/imagen-tui-transform-zh-CN.png" alt="变换预设浏览" width="960"></p>

<p align="center"><img src="assets/screenshots-0.1.10/imagen-tui-params-zh-CN.png" alt="guided_smooth 参数编辑弹窗裁剪" width="760"></p>

参数截图为 `guided_smooth` 编辑弹窗的裁剪。浏览预设并实时预览，调整参数后应用。对库内产物应用会另存新产物。

```bash
imagen ops                                  # 目录
imagen ops --op guided_smooth               # 单个算子
imagen ops --preset '去AI塑料感' --verbose    # 配方详情
imagen transform --file photo.png --preset '像素化'
imagen transform --file photo.png --op 'guided_smooth:radius=4,epsilon=0.001,strength=0.5'
imagen transform --file photo.png --op invert --to out.png
imagen transform --file photo.png --op invert --store --session sketchbook
imagen compare --file a.png --second-file b.png
imagen sheet --files a.png --files b.png --to sheet.png
```

目录覆盖平滑、线条提取、明暗与颜色调整、周期频率抑制、缩放、联系表和图像比较。部分操作参考引导滤波、加权最小二乘和 Local Laplacian 方法，近似实现与变体会注明。

各项变换可能改变：

- 平滑可能损伤细线。
- 锐化可能增加噪声。
- 频率抑制可能删除有意的网点。
- 差异指标只给出数值，结论请打开图片对照。

本地运行 `transform`、`superres run` 或 `matting run` 时，两种来源都能用 `--to PATH` 另存新文件，不会覆盖已有文件。省略 `--to` 时，`--file PATH` 默认在同目录生成 `<stem>.imagen<ext>`，加 `--store --session SES` 则只把处理结果存入该会话。库内产物作为输入且未指定 `--to` 时，结果保存为新产物。

`compare` 可用两个文件或两个产物标识，只返回比较指标。使用 `sheet` 制作联系表时，每个输入文件都要指定一次 `--files`；使用库内图片则传 `--artifacts`。

`元数据提纯`（`--preset '元数据提纯'` 或 `--op strip_metadata`）先应用 EXIF 方向，再重新编码，丢弃 EXIF、XMP、IPTC、C2PA 与 PNG 文本块；ICC 色彩配置保留。PNG 到 PNG 像素不变。它不处理 SynthID 这类像素级不可见水印。结果为新文件或新产物，源文件不变。

按 `t` 混排滤镜、超分与抠图，`u` 直达模型工作台。先选输入，再选输出。默认使用**本机**文件，**库**只指当前会话。`F4` 可浏览路径或选择常用值。流水线最多 20 步，`A` 添加，`Ctrl+↑↓` 排序，`Del` 移除。模型只作示意预览，执行前逐步确认。

```bash
imagen image batch --directory input --to processed --preset 胶片 --recursive
imagen transform --file photo.png --op 'rl_deblur:sigma=1.2,iterations=6' --to sharp.png
imagen video export --file clip.mp4 --to smooth.mp4 --interpolate --fps 30 --temporal-denoise --deflicker
imagen watermark synthid --file photo.png
imagen remote inspect worker
```

`derain` 和 `desnow` 分别减淡短雨丝和小雪点。旧照可按顺序用 `scratch_repair` 去划痕、`defade` 恢复反差、`colorize` 做冷暖双色上色。`dereflect` 减轻局部白色反光。`inpaint` 在矩形内插值，`portrait_retouch` 在椭圆内柔肤，中心 `x,y` 和宽高都是相对整张图的比例。

`object_segment` 从 `seed_x,seed_y` 选中连通的相似色区。`stereo_depth` 要求校正后的左右双目并排图，按 `focal_px`、`baseline_mm` 和 `max_depth_mm` 映射深度，黑色表示无可靠匹配。

**综合修复**：安装 `ai-torch`，把 [InstructIR](https://huggingface.co/marcosv/InstructIR/tree/faa7dcfaa04721d7e0e52d4dbef2abb5f5b5d07a) 的 `im_instructir-7d.pt`、`lm_instructir-7d.pt` 和 [BGE Micro v2](https://huggingface.co/TaylorAI/bge-micro-v2/tree/3edf6d7de0faa426b09780416fe61009f26ae589) 的 `model.safetensors` 放在同一目录。确认两者的 MIT 许可后运行 `imagen transform --file photo.png --op 'instructir:model_dir=/models/ir,task=derain,accept=true' --to clean.png`。任务可选 `denoise` 降噪、`derain` 去雨、`dehaze` 去雾、`deblur` 去模糊、`lowlight` 暗光增强。

**生成修复**：按 `t` 进入后处理，`M` 选生成修复，`P` 调参，`F4` 选择模型目录和蒙版。运行环境需安装 torch、diffusers、transformers 和 safetensors，提前准备可信的 [SD 1.5 Inpainting](https://huggingface.co/stable-diffusion-v1-5/stable-diffusion-inpainting) Diffusers 目录，包含安全检查器及配套配置。审阅并接受模型许可后，将下例的 `accept` 改为 `true`，保存为 `repair.json`，执行 `imagen transform --file photo.png --to repaired.png --pipeline repair.json`。

```json
[{"op":"generative","params":{"mode":"inpaint","model_dir":"/models/sd15-inpaint","mask":"mask.png","prompt":"continuous blue sky","strength":0.85,"steps":25,"seed":42,"feather":3,"accept":false}}]
```

`inpaint` 局部重绘、`remove` 消除杂物都需要同尺寸 8 位灰度蒙版，白色重绘，黑色保护，羽化只向内生效。`restore` 修复旧照，可用蒙版限定面部。`redraw` 整图重绘、`upscale` 放大两倍、`outpaint` 扩图时去掉 `mask`，扩图另指定 `left`、`right`、`top`、`bottom` 中至少一项正像素值。推理长边最多 768 像素，生成细节可能偏离原貌。要保留选区外像素，请输出 PNG 并避免后续全图滤镜。

`instance_labels` 按种子颜色给分离的连通区域编号，背景为 0，最多 255 个实例，推荐保存为 PNG。`hdr_pair` 输入左右并排、对齐的短曝和长曝图，`stops` 指曝光相差的档数，合成后色调映射为半宽 SDR 图。

视频可先逐帧超分再缩放。使用已安装的模型，确认许可后运行 `imagen video export --file clip.mp4 --to large.mp4 --superres realesrgan-x4plus-anime --backend cpu --temporal-sr --accept`。`--temporal-sr` 跨帧融合静止区域细节。默认按源平均帧率输出恒定帧率，保留第一条音轨。

批量后处理使用独立的输入和输出目录。用同一命令续跑，按文件内容与处理参数复用已校验的结果。保留输出目录中的 `.imagen-batch` 回执。模型权重需提前安装。动漫超分可选 `apisr-rrdb-x2` 和 `apisr-grl-x4`；高分辨率抠图可选 `birefnet-hr-matting`。

SynthID 报告默认标为未核验，不自动上传。获得授权后可在 [Gemini](https://support.google.com/gemini/answer/16722517) 核验，按实际结果加 `--observation detected`、`not_detected` 或 `inconclusive`。移除元数据不代表已抹除像素标记。

优先复用已登记端点，`remote inspect` 离线查看当前工作区未结束的任务，`remote status` 刷新能力。`remote remove` 只注销登记，不能停止计费。只关闭自己获授权管理的云端资源，并到平台确认。

普通图像处理工作台中，按 `p` 调参，按 `enter` 应用。模型工作台可按 ACG／修复筛选模型，查看原图和预计输出尺寸，调节后端、分块、重叠与超时。库内产物支持前台或后台执行；外部文件同步执行，同样需要确认许可和预算。按 `s` 管理本机权重与运行时。下载权重和每次运行分别确认。

### 阻塞、后台任务与进度

`transform` 和 `superres run` 默认等待处理结束，`--wait` 显式选择相同行为。使用 `--async` 前先启动 worker；命令返回任务 ID 后，处理继续在后台运行。

```bash
imagen transform ARTIFACT_ID --op 'resize:scale=2' --wait
imagen worker start
imagen transform ARTIFACT_ID --op 'invert' --async
imagen superres run ARTIFACT_ID --model realesrgan-x4plus --accept --async
imagen job get JOB_ID
imagen job wait JOB_ID --timeout 900
imagen job cancel JOB_ID --scope local
```

启动 worker 也会执行已经排队的生成请求，请先检查队列。本地任务记录输入、目标会话、参数和结果；`session show` 同时列出生成与本地处理产物，包括历史处理结果。

CLI 在交互终端的 stderr 显示进度条。JSON 只返回最终结果，JSONL 包含进度事件。TUI 显示相同处理阶段：普通管线计数已完成步骤，模型推理计数已完成分块，加载、编码和保存显示活动指示。远程生成显示可观察的阶段。后台处理完成后，TUI 自动载入新产物。

本地处理有两个可调上限。处理超时按图片尺寸和所选算子自适应；用 `IMAGEN_POSTPROCESS_TIMEOUT`（秒，`0` 表示不限制）或在 `config.json` 写入 `"postprocess_timeout_seconds"` 覆盖它。单次运行时，`transform`、`superres run`、`matting run` 的 `--timeout` 接受 `0` 到 `86400` 之间的有限数值（含小数秒，如 `--timeout 1.5`；`0` 取消本次超时），而等待／执行命令（`job wait`、`batch wait`、`plan execute`）仍要求正整数。工作内存默认 2 GiB；用 `IMAGEN_POSTPROCESS_MEMORY_MB`（MiB，`0` 表示取消上限和确认提示）或在同一文件写入 `"postprocess_memory_mb"` 调整，该文件位于 `imagen-cli` 的平台用户配置目录。超过上限时会先请求确认，而不是静默失败。

处理超时会停止本次计算；`job wait` 超时只停止等待，任务继续运行。本地取消可以停止排队或执行中的处理，不保存半成品图片。

超过默认像素或工作缓冲预算时，Imagen 显示尺寸和内存风险，询问是否继续，默认取消。非交互 CLI 返回 `approval_required`；用户明确接受风险后，用响应中的摘要加 `--budget-approval DIGEST` 重跑同一请求。确认绑定原图内容与处理参数，修改任一项都需要重新确认。内存不足或超时仍会让请求失败。

## 可选超分

[MambaIR v1](https://huggingface.co/cguoh/MambaIR) 在本机或远端 CPU 上按原尺寸修复小图，远端需明确报告所选模型已就绪。先安装 `ai-torch` 扩展，核对 Apache-2.0 许可后再获取权重。彩色高斯降噪选 `mambair-denoise-25`，JPEG 亮度通道去伪影选 `mambair-jpeg-30`。大图逐像素扫描较慢。

```bash
imagen superres run --model mambair-denoise-25 --backend cpu --file noise.png --to clean.png
imagen superres run --model mambair-jpeg-30 --backend cpu --file low.jpg --to repaired.png
```

<details>
<summary>独立模型处理页与本地模型管理页</summary>

<p align="center"><img src="assets/screenshots-0.1.10/imagen-tui-models-zh-CN.png" alt="独立模型处理页" width="960"></p>

按 `u` 选择输入和输出位置后进入模型工作台。图中预览使用本机示例图。

<p align="center"><img src="assets/screenshots-0.1.10/imagen-tui-model-manager-zh-CN.png" alt="本地模型管理：权重尚未下载" width="960"></p>

`s` 打开本地模型管理。截图过程中没有下载权重或运行模型。表内部分许可说明被截断，完整信息以 `imagen superres models` 和来源许可说明为准。

**权重分发注意事项：** Imagen CLI 安装包不含模型权重。分发原始权重或转换后的 ONNX 文件前，请核对原作者和转换者的许可，按要求保留署名、版权声明和许可文本。例如，[SPANV2 赛事仓库](https://github.com/Amazingren/NTIRE2026_ESR)标注了 MIT，但未单列权重分发条款。请先向权利人确认，再分发该权重。

</details>

查看本地模型与许可，不下载权重：

<img src="assets/screenshots-0.1.10/imagen-cli-superres-zh-CN.png" alt="超分模型与许可" width="760">

```bash
imagen superres models
```

选定模型并查阅来源与权重许可后：

```bash
imagen superres fetch --model realesrgan-x4plus --accept
imagen superres benchmark --artifact ARTIFACT_ID --model realesrgan-x4plus
```

显式安装可选推理依赖并下载所选权重（未加 `--accept` 仅预览）：

```bash
imagen superres install --model realesr-animevideov3
imagen superres install --model realesr-animevideov3 --accept
```

也可以只安装运行时，不给 `--model` 即可（第一条仅预览）：

```bash
imagen superres install --backend cpu
imagen superres install --backend cpu --accept
```

命令只安装到当前 ImagenCli 所在虚拟环境，拒绝修改系统 Python。
CUDA 或 OpenVINO 需显式选择 `cuda` 或 `openvino`；检测到其他 ONNX 后端包时拒绝安装，
不会擅自卸载或切换后端，也不安装显卡驱动。安装后请重启 ImagenCli。
源码环境后续执行 `uv run` / `uv sync` 时仍需保留 `--extra ai-onnx`（或所选后端 extra）。
TUI 命令面板提供同样的后端与确认选项。
在把某个后端用于整张图片前，`imagen superres doctor --backend cuda` 会用 32×32 样图跑一个 tile，并报告实际生效的 provider。它证明的是后端，不是画质。

超分、原尺寸降噪与 JPEG 伪影清理使用独立模型处理命令（默认文件模式；需要入库时改传产物 ID 或加 `--store --session`）：

```bash
imagen superres run --file photo.png --model realesrgan-x4plus
imagen superres fetch --model film-degrainer --accept
imagen superres run --file photo.png --model film-degrainer
imagen superres fetch --model dejpg-srformer-light --accept
imagen superres run ARTIFACT_ID --model dejpg-srformer-light
```

旧 `transform --op superres:...` 脚本保持兼容。独立入口复用同一套执行与预算确认链路；与 `transform` 一样可用 `--file`/`--to` 文件优先运行，或加 `--store --session` 入库。

Film-Degrainer（tika）标记为 CC0-1.0；DeJPG_SRFormer_light（Helaman）为 CC BY 4.0，
要求保留署名并说明变更。两者均为 notaneimu 的社区 ONNX 转换，不是官方导出。
`imagen superres models` 显示来源与许可说明；这两种模型不放大图片，也不保证提升画质。

动漫与赛璐璐内容有两种放大模型可选：

```bash
imagen superres install --model realesrgan-x4plus-anime --accept
imagen superres install --model realesr-animevideov3 --accept
```

两者均为 BSD-3-Clause。`realesr-animevideov3` 面向赛璐璐动画帧与平涂色块，
其固定 ONNX 导出记录了上游摘要与参考张量。确定性的 ACG 清理不需要下载模型：

```bash
imagen transform ARTIFACT_ID --preset "ACG 赛璐璐轻修复 (ACG Cel Cleanup)"
imagen transform ARTIFACT_ID --op 'chroma_denoise:radius=2,strength=0.8'
imagen transform ARTIFACT_ID --op 'edge_antialias:radius=1,strength=0.6'
imagen transform ARTIFACT_ID --op 'cel_banding_reduce:strength=0.4'
```

下载会先进入临时目录，按固定 SHA-256 摘要校验，再发布到权重目录。失败或摘要不符不会留下可用权重。

超分运行时和权重只在你执行安装命令并接受许可后安装。源码许可与权重许可分别授予，下载前请阅读权重许可。模型重建纹理时会生成新的细节，这些细节可能与原图不同。

## 本地抠图

本地抠图会预测 alpha 通道。用 `--to` 另存 RGBA 文件，或用 `--store --session SES` 把 RGBA 结果存入会话，原图保持不变。`sticker_outline` 与 `background_blur` 都需要透明通道，直接传普通 RGB 图片会报错。

```bash
imagen matting models
imagen matting install --model birefnet-lite --accept
imagen matting run --file photo.png
imagen matting run --file photo.png --provider local --to cutout.png
imagen transform --file photo.png --preset '抠图贴纸 (Cutout Sticker)'
```

`s` 打开的本地模型表会同时列出超分与抠图两类，并带一个「类别」列。默认权重是 `birefnet-lite`：MIT 许可的 BiRefNet_lite ONNX 导出，输入 1024×1024，在插画与实拍上都能保住发丝软边。权重不随包分发，每条都固定 SHA-256，只有加 `--accept` 才下载。

### 抠图有三个后端家族

| 家族 | 怎么调用 | 算力在哪 | 图片去哪 | 成本 |
|---|---|---|---|---|
| 本地 | `imagen matting run --provider local` | 本机（`--backend cpu/cuda/openvino`） | 不出本机 | 权重，下载一次 |
| 自建 worker | `imagen matting run --provider remote --remote NAME --accept-remote DIGEST` | 你自己构建的容器（Salad、Modal 或任何端点） | 你的端点 | 你付算力 |
| 第三方 API | `imagen matting run --provider api --model owner/name --accept-api DIGEST` | Replicate | **api.replicate.com** | 厂商按次计费 |

一个 `--provider local|api|remote` 统一决定算力在哪；不写时沿用旧推断：厂商 `owner/name` 模型即 `api`、带 `--remote` 即 `remote`、其余为 `local`。三条路严格互斥：`--provider remote` 必须指定 `--remote NAME`（且仅支持库内产物，缺少 `--remote` 会返回 `validation_error`，绝不退回本地）；`--provider local`、`--provider api` 或 `owner/name` 模型与 `--remote` 混用，或给 API 模型显式加本地 `--backend`，都会直接返回 `validation_error` 而不派发。文件输入请用 `--provider local`（或 `api`）。

```bash
imagen matting models                                    # 本地与托管模型并列，带 backend 列
imagen matting run --file photo.png --provider api --model sprited/birefnet-toonout    # 只打印 digest，不上传
imagen matting run --file photo.png --provider api --model sprited/birefnet-toonout --accept-api DIGEST --to cutout.png
```

`sprited/birefnet-toonout` 是默认托管模型：ToonOut，MIT 许可的 BiRefNet 微调，专攻二次元与线稿。`sprited/birefnet` 提供官方变体集合（本命令固定 `variant=general`、`precision=fp32`、`output_format=cutout`），`men1scus/birefnet` 是使用量最大的封装，`m-kunz/birefnet_portrait` 面向人像。`sprited/birefnet-video` 只登记、未实现。

令牌从 `REPLICATE_API_TOKEN`（或 `--replicate-key-ref`）读取，绝不写入配置文件、产物数据库或错误输出。只有 `--accept-api` 携带**本次请求**的摘要（源字节、模型、每个参数）之后才会发生上传。返回的图片无法解码、或尺寸与源不一致，一律判失败且不发布任何产物。

非商用权重被刻意排除在清单之外。例如 Bria RMBG-2.0 是 CC BY-NC 4.0、商用需单独协议，因此不作为默认值。

`--tile 0` 使用模型原生输入边长作为默认分块大小（大图仍会分多块推理）；给正数可覆盖分块大小，`--overlap` 避免接缝落在发丝上。`--feather` 羽化 alpha，`--edge-shift` 移动视觉边界，两者默认都是 `0`。

在 TUI 中打开 transform 页面并选择抠图 preset；模型选择器会把 `api:replicate` 托管模型与本地权重并列显示。Imagen 会先显示上传目标、按次计费说明和请求摘要；只有确认后才上传图片。API 模型不下载权重，也不会进入本地 ONNX pipeline。

显存小的卡上，模型固定的 1024×1024 输入在 fp32 下可能直接分配失败（4 GB 卡就是如此）。`--precision auto` 先用 fp32，遇到分配失败就把已校验的权重派生一份半精度副本、缓存在旁边，然后重试一次；`--precision fp16` 直接走这条路，`--precision fp32` 永不回退。RTX 2050 实测：fp32 在 822 MB 分配上失败、fp16 可用，而与 CPU fp32 参照相比 alpha 最大只差 3/255（平均 0.034/255）。`imagen matting doctor` 会报告 `precision_used` 与 `fp16_cached`。

抠图是预测而非保证：极细发丝、玻璃与半透明材质可能判断错误，抠得不准时边缘会残留原背景颜色。

## 水印移除

除 `watermark resample` 外，本机水印处理运行在独立的 `remove-ai-watermarks` 环境中。单张图片或单个视频用 `--file PATH` 读取本机文件，或用 `--artifact ID` 读取库内产物。用 `--to PATH` 另存新文件，或用 `--store --session ID` 将结果存入库。远端处理需要已入库的产物。只读检查无需选择输出位置。先做只读检查：

```bash
imagen watermark status
imagen watermark identify ARTIFACT_ID
imagen watermark metadata ARTIFACT_ID
imagen watermark classify ARTIFACT_ID
```

`status` 报告隔离环境是否就绪；`identify` 检查 C2PA、EXIF、XMP、IPTC、TC260 与可见标记；`metadata` 不带 `--remove` 时返回同类报告，不发布任何产物。`classify` 只读取像素：默认分类照片属性，加 `--source` 时分类可能的来源管线。它不是来源证明，也不检测 SynthID。

要生成新图片：

```bash
imagen watermark metadata ARTIFACT_ID --remove
imagen watermark visible ARTIFACT_ID
imagen watermark erase ARTIFACT_ID --region 1640,1930,400,100
imagen watermark invisible ARTIFACT_ID --pipeline sdxl-zimage --accept-license
imagen watermark all ARTIFACT_ID --pipeline sdxl-zimage --accept-license
```

- `metadata --remove` 把 AI 元数据剥离到副本中，不处理像素级水印。
- `visible` 用 CPU 后端（`cv2`、`migan` 或 `lama`）移除已注册的可见标记；`--mark NAME` 只处理指定的已注册标记，`--sensitivity strict` 保持高精度检测门限。
- `erase` 用相同的 CPU 填充后端擦除每个 `--region x,y,width,height` 框内的内容。适合注册表未覆盖的标记；区域必须落在图片范围内。
- `invisible` 通过图像模型重建像素，以破坏 SynthID 一类的不可见水印。它需要 GPU，会改变细节并降低保真度。本地没有 SynthID 像素检测器，因此 Imagen 无法证明隐藏水印已经消失。
- `all` 依次执行可见、不可见与元数据移除。它和 `invisible` 一样需要许可证确认与 GPU；不可见阶段没有信号或没有 GPU 时会跳过，其余阶段照常运行。
- 每条管线有各自的许可（`qwen-zimage`、`qwen21-zimage`、`sdxl-zimage`、`chroma-zimage`）；默认是 `sdxl-zimage`，模型栈最小。审阅后再加 `--accept-license`。预计超出内存上限时返回 `approval_required` 与预算摘要；用同一命令加 `--budget-approval DIGEST` 重跑。
- `watermark setup --accept` 用 `visible` extra 创建隔离环境。按需追加 extra，例如不可见处理用 `--extras visible,qwen-zimage`，分类用 `--extras visible,classify,source-classify`，视频用 `--extras visible,video,diffusion`，然后重启 Imagen。`watermark update --accept` 构建并验证新环境后再切换；更新失败会保留旧环境。

### 先降采样再超分

`watermark resample` 可使用本地或已登记 worker（`--remote NAME`）上的超分权重，不能证明水印已被移除。在 TUI 中按 `:` 打开命令面板也能找到该命令。

```bash
imagen superres fetch --model realesrgan-x2plus --accept
imagen watermark resample ARTIFACT_ID --model realesrgan-x2plus
imagen watermark resample ARTIFACT_ID --backend cuda --factor 0.25
```

`resample` 先把图缩小，再用超分模型重建。它改写的是像素统计，不是可被验证的信号：**Imagen 不声称水印已被移除**，报告里始终带 `verified: false`。

它在主进程内运行，不需要 `remove-ai-watermarks` 环境、不需要扩散模型，也不需要额外的许可证确认（权重在你执行 `superres fetch --accept` 时已经确认过）。权重缺失时会直接给出该执行的 `imagen superres fetch --model 名称 --accept`。`--factor` 只用于降采样（`0 < factor <= 1`），默认 `1/scale`，因此输出与源**在舍入后**同尺寸，奇数宽高会因舍入少一像素，所以报告里始终列出 `input_size`、`intermediate_size`、`output_size`，不把变化留在暗处。产物固定写成 PNG（JPEG 源因此改变容器），并保留源里的 ICC profile。`--backend cuda` 会用 GPU，并报告真正生效的 provider。

### 视频

视频和图片一样通过 `session import-image` 导入；Imagen 保存容器字节，并通过 `ffprobe` 读取宽高与媒体类型。先安装 `ffmpeg` 与 `ffprobe`，再给隔离环境加上 `video` extra。

```bash
imagen session import-image SESSION_ID clip.mp4
imagen watermark video identify ARTIFACT_ID
imagen watermark video metadata ARTIFACT_ID
imagen watermark video metadata ARTIFACT_ID --remove
imagen watermark video visible ARTIFACT_ID --mark auto
imagen watermark video all ARTIFACT_ID
imagen watermark video invisible ARTIFACT_ID --noise-std 0.15
```

- `video identify` 只读检查容器来源信息与稳定的可见标记，不写任何文件。
- `video metadata --remove` 用流复制重新封装，不转码视频或音频。
- `video visible` 扫描完整序列，只移除在相邻帧稳定重复的标记；没有匹配时不写产物。
- `video all` 移除稳定的可见标记与已验证的 AI 元数据，并且总会生成输出；`--include-invisible` 追加有损的 VAE 重建。
- `video invisible` 用跨帧共享的噪声场重建像素，会改变分辨率、帧率和细节。本地没有公开的 SynthID 解码器，音频水印会报告为未验证。
- 视频遵循与图片相同的规则：源产物不被修改，只发布新产物。

### 目录批处理

```bash
imagen watermark batch ./images --mode visible --to ./images_clean
imagen watermark batch ./images --mode all --accept-license --to ./images_clean
imagen watermark video batch ./videos --mode all --to ./videos_clean
```

图片批处理模式为 `visible`、`metadata`、`all`、`invisible`；视频批处理模式为 `all`、`visible`、`metadata`。输出目录必须在源目录之外且为空，因此不会覆盖已有文件。单个文件失败会记录在 `data.report.errors`，不中断整批。批处理写入普通文件而不是受管产物，因此不创建 session/产物记录，也没有逐次运行的内存预算摘要；图片 `all` 与 `invisible` 仍要求 `--accept-license`。

## 远程 GPU 端点

推理默认在本地运行。已有 Modal 或 Salad 端点用 `remote add` 登记（Salad Gateway 另加 `--gateway-credential-ref env:SALAD_API_KEY`）。Colab 请先用官方 CLI 登录，再登记**已有**会话。`remote colab` 不接收凭据，不新建运行时，也不安装软件。登记名和会话名均须符合 `[a-z][a-z0-9-]{0,31}`。详见 [worker 环境要求](deploy/README.md#existing-workers-and-colab)。

```bash
imagen remote add worker --endpoint https://worker.example --credential-ref env:WORKER_TOKEN
imagen remote colab notebook --session existing-gpu
imagen remote status worker
imagen remote status notebook
imagen superres run ARTIFACT_ID --model realesrgan-x2plus --remote notebook --remote-gpu T4
imagen watermark resample ARTIFACT_ID --remote worker
imagen watermark video identify ARTIFACT_ID --remote worker --max-seconds 60
imagen watermark invisible ARTIFACT_ID --remote worker --pipeline sdxl-zimage --accept-license
```

`remote add` 先探测 `/v1/meta`，探测失败不会写入登记。凭据只传 `env:` 或 `private:` 引用，不要把密钥写入参数。图片 `invisible`/`all` 先确认许可（`data.license` → `--accept-license`），设上限且超限时再确认预算（`data.budget.digest` → `--budget-approval DIGEST`），最后确认上传（`data.job_digest` → `--accept-remote DIGEST`）。核对目标端点后，用相同命令重跑，保留之前的参数。

单视频 `identify`、`metadata`、`visible`、`all`、`invisible` 即使只检查也须授权上传。目录批处理仍只在本地执行。请使用已入库产物和 worker 已安装的模型，不要传托管 API 模型 ID。TUI 选择已登记的目标只会打开设置，不代表同意上传。

用 `remote jobs list`、`remote job get`、`remote job resume`、`remote job retry-interrupted` 和 `remote job cancel` 查看与恢复已记录的 job。`resume` 重新读取 queued、running 或 succeeded 的任务；`retry-interrupted` 只对 interrupted 任务复用同一摘要。`unknown` 结果会被记录，但不会自动重试。`--max-seconds` 限制队列与共享卷端点的轮询时长；sync 端点在其自身的较短上限内直接返回。

抠图同样可以跑在已登记的 worker 上。镜像必须启用抠图（`IMAGEN_MATTING=1`，默认开启）；`/v1/meta` 会报告 `capabilities.matte`，缺少该能力的 worker 会直接失败，不会退回本地：

```bash
imagen matting run ARTIFACT_ID --remote worker --accept-remote DIGEST
```

`--remote-gpu T4` 要求已有的 `notebook` 会话使用 T4。生成计划时先核对登记信息，上传前再向端点核验，型号未知或不匹配就停止。不指定则不限型号。TUI 命令表单会按所选端点的平台列出可选型号，列表不代表实时库存，选择型号也不会创建实例或换卡。

远程运行 `qwen-zimage` 或 `qwen21-zimage` 时，如果预估用量超过 GPU 总显存，TUI 会弹出提醒，JSON 会在 `data.warnings` 中给出提示。启用 `--cpu-offload` 时，还需留意主机可用内存。

## 部署 worker（Modal 或 Salad）

仓库提供同一套 worker 镜像和两个部署目标：Modal 用 `deploy/modal_app.py`，SaladCloud 用 `deploy/salad/`。这些文件不随 wheel 发布，部署需在仓库检出中运行；[deploy/README.md](deploy/README.md) 说明 Modal 密钥、GPU 规格与验证，[deploy/salad/README.md](deploy/salad/README.md) 说明队列模式。

```bash
modal deploy deploy/modal_app.py
imagen remote add modal --endpoint https://WORKSPACE--imagen-worker-web.modal.run --credential-ref env:IMAGEN_WORKER_TOKEN
imagen remote add salad --endpoint https://GROUP.salad.cloud --credential-ref env:IMAGEN_WORKER_TOKEN --gateway-credential-ref env:SALAD_API_KEY
```

Salad 的 Container Gateway 还需要额外的 `--gateway-credential-ref env:SALAD_API_KEY`；worker 自己的 bearer token 仍放在 `--credential-ref`。推送镜像或创建云资源属于对外动作，只有获得明确授权后才执行。

`imagen deploy` 在仓库检出中管理两套控制面。`deploy status` 只读，报告就绪状态、已登记 remote 与漂移警告；`deploy update` 先打印计划并要求 `--accept`。Salad 改名是同一次调用内先建后删：先预览，分别取得新建与删除旧组的同意，然后一次同时传 `--accept --yes`，两个旗标必须在开始前就给出，ready 之后没有第二次确认，新组 `/readyz` 通过即删旧组。凭据接受 `env:NAME` 或 `private:NAME`；`imagen deploy secret set --name NAME --key-file PATH` 把密钥写入私有存储，只回显引用。每条 Salad 命令都需要 `--salad-org` 与 `--salad-project`，可以写在命令行上，也可以写成 `config.json` 里的 `deploy.salad.organization` 和 `deploy.salad.project`。

要在 `deploy update` 中申请 GPU，Modal 可加 `--modal-gpu L4`，Salad 可加 `--salad-gpu RTX-3090`。部署后用 `remote status NAME` 查看 worker 实际报告的型号。

```bash
imagen deploy status --vendor salad --name imagen-worker-3090 --salad-key-ref env:SALAD_API_KEY --worker-token-ref env:IMAGEN_WORKER_TOKEN --salad-org ORGANIZATION --salad-project PROJECT
imagen deploy update --vendor salad --name imagen-worker-3090 --image ghcr.io/nekoccn/imagen-worker:0.1.34 --salad-key-ref env:SALAD_API_KEY --worker-token-ref env:IMAGEN_WORKER_TOKEN --salad-org ORGANIZATION --salad-project PROJECT --accept
```

两套镜像需要显式构建；私有包推送时还要先登录 registry：

```bash
imagen deploy build --tag 0.1.34 --image ghcr.io/nekoccn/imagen-worker:0.1.34 --accept
imagen deploy build --tag 0.1.34 --image ghcr.io/nekoccn/imagen-worker-queue:0.1.34 --image-target salad-queue --base-image ghcr.io/nekoccn/imagen-worker:0.1.34 --salad-queue-worker-url-ref env:SALAD_QUEUE_WORKER_URL --accept
imagen deploy build --tag 0.1.34 --image ghcr.io/PRIVATE/worker:0.1.34 --push --registry-user-ref env:REGISTRY_USER --registry-password-ref private:registry-password --accept
```

`--image-target worker` 构建基础 worker；`--image-target salad-queue` 在其之上构建 Salad 队列镜像，需要厂商 Queue Worker 下载地址，该二进制不会用公开 URL 直接固化进镜像。registry 密码只通过 stdin 交给 `docker login`，错误输出中会被脱敏。`--matting-runtime gpu` 装 CUDA 版运行时和 pip 的 CUDA/cuDNN wheel，而不是仅 CPU 版。

带 `--push` 时还会把 manifest 的每一层改写成 OCI media type。Docker legacy builder 会在 OCI 基础镜像之上用 Docker 类型标记自己产生的层，Modal 的解包器会以 `unsupported mediatype` 拒绝这种混合；改写只改标签，不动层的字节。

`deploy remove` 删除 Salad 容器组或停止 Modal 应用。它是专用删除命令（Salad 改名同样会删除旧组，见上），因此需要同时给 `--accept` 与 `--yes`；Salad 侧会先读取该组，所以名字打错会直接报错，而不是静默返回成功：

```bash
imagen deploy remove --vendor salad --name imagen-worker-3090 --salad-key-ref env:SALAD_API_KEY --salad-org ORGANIZATION --salad-project PROJECT --accept --yes
imagen deploy remove --vendor modal --modal-token-id-ref env:MODAL_TOKEN_ID --modal-token-secret-ref env:MODAL_TOKEN_SECRET --accept --yes
```

## Agent skills

把图片发给助手，说明想要的效果即可。助手直接使用附图，不要求你输入路径或转换成产物 ID。明确要求生成或编辑一张图就会执行，即使输入多张图或费用未知，也不再二次确认。助手优先使用你指定的供应商，其次沿用会话配置，只有无法确定时才询问，不擅自切换。整批提交和 Vibe 编码仍需单独授权。

```bash
imagen                                   # 终端入口：工作台、技能管理或帮助
imagen skills                            # 统一交互式技能管理
imagen skills install                    # 范围 → agent → 技能子集 → 确认
imagen skills update                     # 同一流程；更新已有副本
imagen skills uninstall                  # 同一流程；默认安全卸载
imagen skills list --no-interactive       # 直接查看状态，不提问
imagen skills install imagen --scope global --target claude-code
imagen skills update imagen --scope global --target claude-code
```

在人机交互终端中，`imagen skills` 提供状态、安装、更新、卸载菜单；不带参数的子命令从范围选择开始进入同一流程。可以选择 project/global 范围、agent 目标，以及 `imagen`、`imagen-assets`、`imagen-batch` 中的部分或全部技能。最后显示操作、范围、技能、目标目录和等价 CLI 命令。

- 操作、范围、确认使用数字菜单，回车接受显示的默认值。勾选列表中方向键移动、空格切换、`a` 切换全选、回车接受所选项；`b` 返回上一步，`q` 取消。最终确认前不修改文件。空选择不会静默替换为其他目标。
- 默认安全模式，保留本地修改。强制模式要求安装/更新时输入 `overwrite`，卸载时输入 `remove`。只处理受管副本，不覆盖非受管目录或符号链接路径。确认时取消或返回不会丢失修改。
- 初始范围为 project，默认勾选共享目标 `universal` 和检测到的 agent 目录，以及全部内置技能。global 范围仅显示支持该范围的 agent。请检查显示的实际路径，尤其是设置过 agent 专用环境变量时。
- 显式参数仍然有效，不进入完整向导。交互式安装/更新/卸载若没有 `--target`，仍显示 agent 选择器。可重复 `--target` 或使用 `--target all`；技能可用位置参数或重复 `--skill`；全局范围可用 `--scope global` 或 `--global`。
- 非终端、`--no-interactive` 或机器输出模式不提问。原有子命令保持 project、universal、全部技能、不强制的默认行为。脚本中的裸 `skills list` 仍检查两个范围。`imagen skills` 本身需要交互终端，脚本需指定子命令。非交互模式下裸 `imagen` 仍输出帮助。
- `skills update` 使用已安装 CLI 内置的技能，不升级 CLI 软件包。未安装的副本会提示安装命令；重复安装会报告已有副本并提示 update；重复更新或卸载可安全执行。显式 `--force` 保持原义，删除修改过的受管技能还需要 `--yes`。

在 TUI 中打开 **更多操作 → Agent 技能**，也可以在命令面板选择 `skills`。选好范围，用空格勾选目标 agent，再选中一行技能。按 `i` 安装、`u` 更新、`d` 卸载、`r` 刷新。清空目标后无法执行更改。卸载需要确认，丢弃本地修改还需单独确认。确认强制卸载时会自动提供 CLI 所需的 `--yes`。

查询仅支持项目范围的目标时要指定范围，例如 `imagen skills list --scope project --target promptscript --agent`。

命令表单遇到错误时保留输入，包括 timeout 等执行选项错误。

交互入口和 TUI 覆盖常见图片、端点工作流，但不代表所有 CLI 参数都有专用向导。机器格式（`--agent`、`--output json/jsonl`）和无人值守（`--no-interactive`）仍显式指定。可在 `imagen` 启动菜单中选择图片工作区，也可使用 `--workspace`；批量 JSON 输入和高级部署配置保留 CLI/schema 接口及命令面板表单。

## 机器接口

`--agent` 返回单个 JSON envelope；`--output json` 相同；`--output jsonl` 输出事件流。

```json
{
  "schema_version": 1,
  "ok": false,
  "status": "approval_required",
  "data": {},
  "error": {
    "type": "approval_required",
    "message": "...",
    "retryable": false,
    "accepted_maybe": false,
    "next_actions": []
  }
}
```

中英文下 JSON 键、状态名和标识完全一致，只有人类可读的消息文本跟随界面语言。

退出码：

| 码 | 含义 |
| --- | --- |
| 0 | succeeded、accepted、approved 或 planned |
| 2 | 参数错误或不支持的能力 |
| 3 | 认证或权限错误 |
| 4 | 未找到 |
| 5 | 冲突 |
| 6 | 等待超时、结果未知或需要批准 |
| 7 | 失败、保存失败或取消 |
| 8 | 内容安全拒绝 |
| 9 | 部分成功 |

`imagen schema COMMAND` 返回输入、数据与事件 schema；`imagen --agent help` 返回命令索引与调用规则。

## 数据与隐私

会话、计划、任务、受管图片、缓存和私有凭据都保存在工作区中，默认位于用户数据目录。使用 `--workspace PATH` 可以切换工作区。

- 生成与编辑会把提示词和必要输入发送到配置的端点，适用该端点的保留、日志和计费政策。
- 会话导出不包含私有凭据。
- 供应商错误只保留安全分类；原始响应内容不会出现在人类输出中。
- 结果未知的创建等你核对任务，Imagen 不会自动重试。
- 生成图片的后处理操作会写入新文件或新产物，源文件保持不变。使用本地文件作为输入时，只有加 `--store` 才会把结果存入工作区。`compare` 只返回比较指标。
- 模型权重只在你接受许可后下载。
- 提权只在交互确认之后发起。

## 语言

帮助、人类可读输出、错误和 TUI 默认使用英文。

```bash
imagen --zh help                  # 单次命令使用中文
imagen --en help                  # 强制英文
export IMAGEN_LANG=zh-CN          # 仅当前 shell
imagen language zh-CN             # 保存为默认
imagen language                   # 查看已保存的默认
imagen tui
```

`--zh` 和 `--en` 是快捷参数，`--lang en|zh-CN` 是显式写法。语言参数优先于 `IMAGEN_LANG`，同一条命令只能使用一个语言选项。

`imagen language [en|zh-CN]` 会把默认语言写入平台配置目录（Imagen 用户配置路径下的 `config.json`，仅本人可读）。TUI 内按 `l` 同样会保存，重启后保持。优先级依次为：命令行参数、`IMAGEN_LANG`、已保存的默认值、英文。

## 常见问题

**`approval_required`。** 使用 `--plan-only` 时先审阅计划，再带摘要执行 `plan approve` 与 `plan execute`。本地大图处理则先审阅预算报告，再加 `--budget-approval DIGEST` 重跑同一请求；预算摘要对应一次独立的确认，与生成计划批准分开。

**结果为 `unknown`。** 不要重跑请求。先用 `job get` 核对；如果已有持久响应，使用 `job fetch` 或 `job reconcile`。

**模型不存在。** 运行 `models refresh --profile NAME`，或用 `models add --profile NAME --id MODEL` 手动声明。

**端点拒绝编辑或某个参数。** 能力取决于供应商和模型。检查 `providers`、模型目录和端点文档。

**TUI 预览不可用。** 图片预览需要 truecolor 终端；产物仍可用 `o` 或 `imagen asset open` 打开。

**skill 无法卸载。** 目录未托管、是符号链接，或安装后被本地修改。先检查报出的路径；已修改的受管 skill 需要 `--force --yes`，未托管目录不会被接管。

**超分在推理前失败。** 缺少运行依赖或权重。运行时用 `superres install --backend cpu --accept` 安装；权重先运行 `superres models`，审阅许可后执行 `superres fetch --model NAME --accept`。

**水印命令报告缺少环境。** 审阅计划后运行 `imagen watermark setup --accept`，再用 `imagen watermark status` 检查。这些操作留在隔离环境中，不会导入 TUI 或 CLI 进程。`watermark resample` 是例外：它使用超分权重，在本地主进程内运行。

**视频命令报告缺少 ffmpeg 或依赖。** 安装 `ffmpeg` 与 `ffprobe`，运行 `imagen watermark setup --extras visible,video,diffusion --accept`，然后重启 Imagen。`video invisible` 与 `--include-invisible` 是有损的，无法证明 SynthID 已被移除。

**命令返回 `permission_denied`。** 重试前先检查文件权限与所需的平台权限。在支持的平台上，交互式终端可以询问是否提权重跑同一命令，默认否。机器输出模式、`--no-interactive` 和 TUI 不会发起 UAC；agent 必须先询问人类，再执行任何提权操作。

## 新更新

当前版本为 [v0.1.43](https://github.com/NekoCCN/ImagenCli/releases/tag/v0.1.43)。

- **图片导出**支持单图和整个目录。`--percent 50` 将宽高各缩小一半，`--max-percent 50` 将文件体积限制在原来的一半以内。
- **动图与视频**支持透明通道映射、抽帧、GIF／APNG／动态 WebP 互转。进入**更多 → 导出视频 / GIF** 可截取视频片段。

- **交互式入口：**运行 `imagen`，选择图片工作区、打开工作台或进入 Skills 管理。
- **一致的 Skills 维护：**安装、状态、更新和卸载共用范围、Agent 和技能子集选择，执行前可审阅，保护本地修改。
- **可恢复的表单：**TUI 校验失败保留输入，覆盖技能修改需要单独确认。

此外还支持：

- **NovelAI 兼容生成**：CLI 与 TUI 支持文生图、单图 img2img、Vibe 灵感参考和精确角色参考。
- **独立 Vibe 准备流程**：执行前审阅编码上传与潜在费用，完全匹配的编码可从本地私有缓存复用。
- **显式网关传输方式**：Vibe 编码默认采用官方 JSON，按网关文档可选择 multipart；生成请求仍用 JSON。
- **更新随包 Skills**：补充 NovelAI 工作流与批量任务检查指引。

NovelAI 工作流已通过离线测试。托管抠图、本地水印重采样和远程任务清理仍可使用。

水印工作台还包括：

- **图片**：`watermark identify`、`metadata`、`visible`、`erase`、`invisible`、`all`、`classify`，并保留许可证与内存预算确认。
- **视频**：`watermark video identify`、`metadata`、`visible`、`all`、`invisible`，包括流复制元数据移除与稳定可见标记移除。
- **批处理**：`watermark batch` 与 `watermark video batch` 把目录处理到新的空输出目录，不修改源目录。
- **隔离 extras**：`watermark setup --extras ...` 只安装任务需要的依赖组，例如 `visible,video,diffusion`。

## 后续发展

- **端点执行**：在现有本地队列与 worker 之外，补齐远程异步任务处理。
- **图像质量**：扩展插画、摄影等领域的视觉对照与用户偏好评价；完成前，后处理保持 experimental。
- **平台支持**：补充 Windows 实机验证，改进 Windows/macOS 处理资源控制。尺寸、缓冲和超时检查尚未达到完整沙箱的程度；Linux 地址空间限制只管虚拟地址空间，RSS 和显存仍可继续增长。
- **语言支持**：增加更多界面语言。默认英文，中文可通过 `--lang zh-CN` 或 `IMAGEN_LANG=zh-CN` 使用。
- **界面一致性**：完善批量和 worker 的独立 TUI 工作流；命令面板与本地模型管理已可用。

## 开发

```bash
uv sync --group dev --extra tui --extra postprocess
uv run pytest
uv run ruff check .
uv run mypy src
```

默认测试离线运行。live 供应商测试标记为 `live`，需要显式授权和凭据，不属于日常开发流程。

源码结构：

| 路径 | 职责 |
| --- | --- |
| `src/imagen_cli/cli` | 入口、命令注册、渲染器、TUI |
| `src/imagen_cli/application` | 规划、执行、产物、会话、后处理、skills |
| `src/imagen_cli/domain` | 契约、标识、错误 |
| `src/imagen_cli/providers` | 端点适配器 |
| `src/imagen_cli/execution` | 队列、worker、已配置执行 |
| `src/imagen_cli/storage` | SQLite、产物、私有状态、工作区安全 |

## 参与贡献

使用问题或可复现的错误请[提交 issue](https://github.com/NekoCCN/ImagenCli/issues)，附上 Imagen 版本、操作系统、命令和脱敏后的错误。不要附带 API key、供应商原始响应或私有工作区导出。已发布的变更见 [Releases](https://github.com/NekoCCN/ImagenCli/releases)。

欢迎范围明确的修改。行为变化请补充测试，确保预览离线完成；未经明确授权，不新增 live 或付费端点测试。

## 致谢

Imagen 建立在开源工作之上。以下是它所依赖项目的引用，不代表背书或隶属关系。

- [remove-ai-watermarks](https://github.com/wiltodelta/remove-ai-watermarks)，作者 Victor Kuznetsov（wiltodelta），Apache-2.0：水印识别与移除引擎。Imagen 在隔离环境中运行它；可见标记注册表、元数据剥离、扩散管线与视频配置均来自上游作者。上游缺陷请向上游报告。
- [FFmpeg](https://ffmpeg.org/) 与 FFprobe：视频容器检查、重新封装与转码。它们作为独立可执行文件运行，适用你所使用 FFmpeg 构建的许可。
- [Textual](https://textual.textualize.io/)：终端界面框架。
- [Pillow](https://python-pillow.org/)：图像解码与编码。
- [ONNX Runtime](https://onnxruntime.ai/)、[OpenVINO](https://docs.openvino.ai/) 与 [PyTorch](https://pytorch.org/)：可选的本地推理运行时。模型权重保留各自的许可；下载前用 `imagen superres models` 查看。

## 许可证

Imagen 源码采用 [MIT License](LICENSE)。第三方依赖、端点服务和模型权重适用各自的许可与条款。
