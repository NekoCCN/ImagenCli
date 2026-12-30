# Changelog

## 0.1.45

### 中文

- 合入 MartLLM 同步图片适配器：`google/nano-banana-pro` 和 `venice/z-image-turbo` 支持生成，`google/nano-banana-pro-edit` 支持最多 8 张图的编辑。感谢 @al-global-tech 的贡献！
- 改进 Windows CI 中 TUI 导出菜单测试等待焦点和滚动的时序。

### English

- Added the MartLLM synchronous Images adapter: `google/nano-banana-pro` and `venice/z-image-turbo` generate images, and `google/nano-banana-pro-edit` edits up to eight inputs. Thanks to @al-global-tech!
- Stabilized the TUI export-menu test on Windows by waiting for menu focus and scrolling.

## 0.1.44

### 中文

`imagen-cli[vertex]` 现在要求 `pyasn1>=0.6.5`，修复 CVE-2026-119194。感谢 @anu-agent 在 #5 中提醒。

### English

`imagen-cli[vertex]` now requires `pyasn1>=0.6.5` to address CVE-2026-119194. Thanks to @anu-agent for reporting this in #5.

## 0.1.43

### 中文

- **执行方式变更：`generate` 和 `edit` 默认直接发送请求，可能产生费用。** 脚本只想预览时加 `--dry-run`，需要分步批准时加 `--plan-only`。批量生成用 `batch submit --yes` 确认。
- 一条提示词可搭配多张图：`imagen edit --session poster --prompt '把图一的主体放到图二的背景上' --input a.png --input b.jpg`。按所选提供方和模型校验输入数量。
- TUI 按 `g` 输入提示词并粘贴图片路径，`F6` 粘贴剪贴板图片。可混选本机和库中的图，用 `Ctrl+↑↓` 调整顺序、`Del` 移除。
- 三份 Skills 同步了附图、提供方选择和批量确认规则。

### English

- **Behavior change: `generate` and `edit` now send requests immediately and may incur charges.** Use `--dry-run` for offline previews or `--plan-only` for separate approval. Confirm provider batches with `batch submit --yes`.
- Attach images in order: `imagen edit --session poster --prompt 'Place the subject from image 1 on the background from image 2' --input a.png --input b.jpg`. Input limits follow the selected provider and model.
- In the TUI, press `g` and paste image paths into the prompt or press `F6` to paste a clipboard image. Mix files and library images, reorder with `Ctrl+↑↓` and remove with `Del`.
- All three Skills now cover attachments, provider selection and batch confirmation.

## 0.1.42

### 中文

- 按 `t` 打开后处理。「单步」集中展示基础处理和模型，按 `A` 将当前设置加入流水线。
- 按 `L` 编排流水线。`A` 追加，`I` 在选中步骤后插入，`D` 复制，`Enter` 调参。
- 调参时点击 `−` / `+` 或按 `Ctrl+↑↓` 微调数值，`Ctrl+Enter` 保存。

### English

- Press `t` to browse tools and models together in Single mode. Press `A` to add the current settings to a pipeline.
- Press `L` to edit the pipeline. Use `A` to append, `I` to insert after the selected step, `D` to duplicate and `Enter` to edit.
- Adjust numbers with `−` / `+` or `Ctrl+↑↓`. Save with `Ctrl+Enter`.

## 0.1.41

### 中文

- 按 `t` 打开后处理，`L` 编排滤镜和模型，`M` 添加模型，`P` 逐步调参，`F4` 浏览路径和常用值。`imagen image batch` 支持去重与续跑。
- 新增 SD 1.5 局部重绘、消除、扩图、旧照修复、整图重绘和 2 倍扩散放大。支持灰度蒙版、向内羽化与随机种子。
- 接入 InstructIR、MambaIR、APISR 和 BiRefNet HR，增加双曝光合成、选区分割、双目深度、去划痕等工具。模型权重按需单独准备，使用前请核对许可。
- 视频导出支持 Real-ESRGAN 逐帧超分和 `--temporal-sr` 稳帧，以及时序降噪、去闪烁和插帧。
- `imagen watermark synthid` 记录人工核验结果和文件摘要。`imagen remote inspect` 查看端点和任务状态，复用已有注册并防止重复提交。

### English

- Open postprocessing with `t`, compose with `L`, add models with `M`, edit steps with `P` and browse with `F4`. `imagen image batch` deduplicates inputs and resumes verified results.
- Use SD 1.5 for masked edits, removal, outpainting, restoration, redraw and 2× diffusion upscaling. Control the seed and feather inside the mask.
- Add InstructIR, MambaIR, APISR, BiRefNet HR, exposure fusion, segmentation, stereo depth and scratch repair. Prepare weights separately and review their licenses before use.
- Export video with frame-by-frame Real-ESRGAN, `--temporal-sr` stabilization, temporal denoising, deflickering and interpolation.
- Record manual verification and file digests with `imagen watermark synthid`. Inspect endpoints with `imagen remote inspect`, reuse registrations and avoid duplicate submissions.

## 0.1.40

### 中文

- 在 TUI 按 `i` 打开本机图片，再选择转换、压缩、缩放、滤镜、超分或抠图。选择视频会打开视频导出流程。
- 输入和输出可分别选择 **本机** 或 **库**。默认使用本机文件，库仅指当前会话。按 `t` 进入普通变换，按 `u` 进入模型处理。
- CLI 和 Skills 同步支持文件与库之间的处理。用 `--file` 或 `--artifact` 选择来源，用 `--to` 另存文件。图片和视频导出可用 `--store --session ID --format FMT` 将结果直接存入库。

### English

- Press `i` to open an image and choose conversion, compression, resizing, filters, upscaling or background removal. Video files open the video export flow.
- Choose **Local** or **Library** independently for input and output. Local files are the default. Library refers to the current session. Press `t` for transforms or `u` for model processing.
- The CLI and bundled skills support file and library workflows. Choose `--file` or `--artifact` for input and `--to` for local output. For image and video exports, use `--store --session ID --format FMT` to save the result directly to the library.

## 0.1.39

### English

- Convert and resize individual images or folders with `image export`. Set a byte limit or a percentage of the original file size for JPEG, WebP and AVIF.
- Map channels or masks to alpha, extract frames and convert GIF, APNG and animated WebP.
- Use `video export` with FFmpeg to trim, resize, mute or transcode video and make GIFs. Both export tools are available in the TUI’s More menu and the Imagen skills.

### 中文

- `image export` 支持单图和目录批量转格式、等比缩放。JPEG、WebP 和 AVIF 可按字节数或原文件体积百分比压缩。
- 支持通道或蒙版映射到 Alpha、抽帧，以及 GIF、APNG 和动态 WebP 互转。
- `video export` 通过 FFmpeg 截取、缩放、静音、转码或制作 GIF。TUI 的「更多」菜单和 Imagen 技能同步支持两种导出操作。

## 0.1.38

### English

- Generate images asynchronously with ImagineArt. Thanks @sx4im!
- Run image post-processing in a connected Google Colab session.
- Select a GPU for Colab, Modal or Salad. Get a warning when Qwen may need more VRAM than the GPU has.

### 中文

- 支持 ImagineArt 异步生图。感谢 @sx4im 的贡献！
- 可将图片后处理交给已连接的 Google Colab 会话。
- Colab、Modal 和 Salad 支持指定 GPU。Qwen 预计显存不足时会提前提醒。

## 0.1.37

### English

- Fix Linux CUDA super-resolution and matting jobs that could fail even when `doctor` passed. CUDA workers now allow 64 GiB of additional virtual address space for driver mappings without reserving physical RAM or raising the image-processing approval budget. CPU-only and ordinary filter limits are unchanged.

### 中文

- 修复 Linux 下 CUDA 超分和抠图通过 `doctor` 自检后实际运行仍失败的问题。CUDA 工作进程为驱动映射提供 64 GiB 的额外虚拟地址空间上限，不预占物理内存，也不提高图片处理的审批预算。纯 CPU 和普通滤镜的限制保持不变。

## 0.1.26

### English

- Add an interactive `imagen` launcher with image workspace selection and a unified `imagen skills` manager. Bare Skills maintenance commands guide scope, agents, skill subsets, and final review; back and cancel paths make no changes.
- Keep explicit options and unattended behavior compatible. Support positional skill names, scope-aware target selection, and consistent install/update/uninstall guidance in CLI, TUI, help, and bundled Skills.
- Protect locally edited managed Skills and unmanaged content; reject unsafe symlink updates. Require explicit interactive confirmation before overriding managed edits.
- Keep invalid TUI form input for correction, improve array entry hints, validate shared execution controls, and explain how to install the optional TUI extra.
- Recognize terminated Linux workers even when their parent has not reaped them.

### 中文

- 新增 `imagen` 交互式启动菜单，可选择图片工作区并进入统一的 `imagen skills` 管理。无参数 Skills 维护命令引导选择范围、Agent、技能子集并审阅，支持返回和取消。
- 保留显式选项与无人值守行为。支持位置参数技能名、按范围选择目标，并同步 CLI、TUI、帮助和内置 Skills 的安装、更新及卸载指引。
- 保护已托管技能的本地修改和非托管内容，拒绝不安全的符号链接更新；覆盖修改需明确确认。
- TUI 校验失败保留输入，改善数组输入提示、执行选项校验及可选 TUI 依赖安装指引。
- 修复 Linux 工作进程已结束但尚未回收时仍被误报存活的问题。

## 0.1.25

### English

- Fix timing-sensitive NovelAI TUI tests by waiting for form transitions and callbacks to finish.
- Add regression coverage for delayed Vibe form dispatch. Runtime behavior and API compatibility are unchanged.

### 中文

- 修复 NovelAI TUI 测试的时序问题，等待表单切换和回调完成后再检查结果。
- 补充 Vibe 表单延迟调度的回归测试。运行时行为与接口兼容性未变。

## 0.1.24

## English

- Add NovelAI-compatible text-to-image, single-image img2img, Vibe inspiration, and precise character references to the CLI and TUI.
- Add separate Vibe encoding plans and approvals, with matching encodings kept in a private local cache. Encoding may incur a separate charge.
- Use official JSON Vibe encoding by default; support explicit multipart encoding for documented gateways. Generation remains JSON, with no automatic fallback or retries.
- Update bundled Skills with NovelAI workflows and batch inspection guidance.

Compatibility is covered by offline tests, not live or paid service verification. Inpainting, streaming previews, Director Tools, account/balance management, and automatic pricing are not supported. Unknown outcomes may already have incurred a charge; review before trying again.

Install the wheel or source distribution attached to this release. Python 3.12+ is required.

## 中文

- CLI 与 TUI 新增 NovelAI 兼容文生图、单图 img2img、Vibe 灵感参考和精确角色参考。
- 新增独立的 Vibe 编码计划与批准流程，完全匹配的编码保存在本地私有缓存中。编码可能单独收费。
- Vibe 编码默认使用官方 JSON；可按网关文档显式选择 multipart。生成请求仍为 JSON，不会自动回退或重试。
- 更新随包 Skills，补充 NovelAI 工作流与批量任务检查指引。

兼容性仅经离线测试，未经实际或付费服务验证。不支持局部重绘、流式预览、Director Tools、账号／余额管理和自动报价。结果未知时可能已产生费用，请审阅后再决定是否重新尝试。

可安装本次发布附带的 wheel 或源码包，需要 Python 3.12+。
