# TODOS

## Cloud acceptance run for watermark removal (layer 3) — not run yet

- **What:** Execute the seven-step acceptance in `deploy/README.md` against a real Modal L4 endpoint: `identify` → `metadata --remove` → `visible` → `erase` → `classify` → `invisible` → `all`, then `matting run --remote`. Record status, elapsed time, `raiw_version`, output sha256 and the measured cost.
- **Why:** Layer 1 (offline contract tests) proves the parameter translation only. Nothing has yet shown that the deployed image really serves the new `erase`/`classify` routes, that `raiw_version` is `0.53.0` there, or that the GPU stages run inside the memory cap.
- **Pros:** Turns "the contract accepts it" into "the endpoint did it"; catches image/overlay drift that no offline test can see.
- **Cons:** Needs the worker secret, a `modal deploy`, and GPU spend; failure modes are network-shaped and cost money to reproduce.
- **Context:** `deploy/modal_app.py` now overlays `app.py`, `worker_cli.py`, `superres.py` and `matting_fp16.py`, so the run exercises the checked-out code. Layer 1 lives in `tests/fault/test_worker_watermark_contract.py` (16 cases, offline).
- **Depends on / blocked by:** explicit authorization to deploy and spend; `imagen-worker-auth` secret; `IMAGEN_MODAL_GPU=L4`.

## `watermark resample` on the worker — deliberately out of scope

- **What:** Expose the downscale→super-resolution removal as a worker operation (`watermark.resample`) so it can run on a remote GPU.
- **Why:** It is the only removal path that needs no `remove-ai-watermarks` stack (pure onnxruntime), so it would be the cheapest remote operation by far.
- **Pros:** Reuses the existing sync contract; a worker without raiw could still remove watermarks.
- **Cons:** Needs super-resolution weights baked into the image (another ~64 MB per model) and a decision about which model the worker owns; also needs a licence story for a second weight family on the server.
- **Context:** `worker_cli.OPERATIONS` must NOT gain the name without an explicit dispatch branch — the chain ends in `else: _invisible(...)`, so an unhandled name would silently run the diffusion engine. This is recorded in the design doc (N2).
- **Depends on / blocked by:** the layer-3 acceptance above, plus an image-size budget decision.

## Review leftovers from the watermark branch (minor, ledgered)

- **What:** Three items the whole-branch review raised and the fix pass deliberately left: (a) `engine["precision"] = "injected"` for a caller-provided runner is not a precision value; (b) no `converting_model` progress event during the first fp16 derivation (~1 min); (c) the `--remote` guard inside `container.py`'s resample branch is unreachable behind `additionalProperties: false` and stays only as defence for direct callers.
- **Why:** Each is a small honesty/observability gap, not a defect.
- **Pros:** (a) removes a value that can mislead a `precision_used` consumer; (b) makes the first fp16 run look like work instead of a hang.
- **Cons:** (c) deleting the guard would make direct (non-CLI) callers silently route to raiw.
- **Context:** Full reasoning is in `.superpowers/sdd/2026-11-08-watermark-resample-and-cuda-tests/progress.md`.
- **Depends on / blocked by:** nothing.

## Remote job retention and cleanup

- **What:** Add a retention policy for `remote_jobs`, the Modal `imagen-jobs` volume, and Salad S4 results — for example delete terminal jobs older than N days and report reclaimed bytes.
- **Why:** These stores grow with every paid job and are invisible to `imagen cache purge`; a full volume surfaces later as silent `unknown` failures.
- **Pros:** Bounded storage; a clear failure mode instead of a full volume; reuses the existing cache audit/plan/purge flow.
- **Cons:** Touches three backends (SQLite, Modal Volume, S4); deletion needs an explicit owner policy and tests.
- **Context:** No remote path exists yet. Start at `remote_jobs` and the `/jobs` volume after the worker lands; S4 follows. `cache_service.purge()` currently audits artifacts, plans and approvals only. Now more urgent: layer-3 acceptance writes real jobs into these stores.
- **Depends on / blocked by:** the Salad queue worker and the worker image (design §3.3).

_Added by /plan-eng-review on 2026-11-02 (D5)._

## Shipped 2026-11-08 (branch `feat/watermark-resample`, merged to `main` as b672f62)

- `imagen watermark resample` — downscale then super-resolution removal; in-process, no raiw, no weight download, `--factor` keys the report's `input_size`/`intermediate_size`/`output_size` so the size change is never silent; always `verified: false`.
- Cloud contract now accepts `watermark.erase` and `watermark.classify`; read-only remote operations report the worker's real status instead of a blanket `succeeded`, and `remote job resume` handles both.
- Layer-1 contract tests: 16 cases driving real worker code through `create_app` with a fake `remove_ai_watermarks`.
- `superres.is_out_of_memory` + `_open_session`: allocation failures are classified at session construction too.
- `matting --precision auto|fp32|fp16`: a 4 GB card can now matte on CUDA by deriving a cached half-precision copy (measured: fp32 OOM at 822 MB, fp16 runs, alpha differs from the CPU reference by max 3/255, mean 0.034/255).
- `cuda` pytest marker with a conftest guard that skips when the provider, the pinned weights or `onnxconverter-common` is absent.
- `onnxconverter-common` declared in the `ai-onnx` / `ai-onnx-gpu` extras; mypy overrides keep optional onnx stubs from and blocking the gate.
- Verification at merge: `uv run pytest` 2126 passed / 5 skipped, `ruff check .` clean, `mypy src` clean, `pytest -m cuda` 3 passed on an RTX 2050.

## Shipped 2026-11-09 (Replicate 托管抠图)

- `imagen matting run --model owner/name` 走 Replicate predictions：`sprited/birefnet-toonout`（默认，ACG 专用）、`sprited/birefnet`、`men1scus/birefnet`、`m-kunz/birefnet_portrait`，四个版本全部钉死；`sprited/birefnet-video` 只登记未实现。
- `--accept-api <digest>` 两阶段闸门：摘要绑定源字节 + 模型 + 参数，未确认前零网络请求；闸门文案写明图片会上传到 `api.replicate.com` 与计费说明。
- 三条抠图路径写死互斥：本地（`--backend`）、自建 worker（`--remote`，Salad/Modal）、第三方 API（`--model owner/name`）；`--remote` + API 模型、或 API 模型 + 显式 `--backend` 都是 `validation_error`。
- `matting models` 并列展示 local 与 `api:replicate` 两族（TUI 权重面板只列本地，因为它只管下载/选择权重）。
- 凭据只经 `env:REPLICATE_API_TOKEN` 解析（`--replicate-key-ref` 可换），不落配置、不进产物库、错误输出按前缀脱敏。
- 验收（2026-11-09，真图）：4 个模型 7 次真跑全部尺寸一致，耗时 7–50 s；不透明背景图上 toonout/sprited 软边 0.83 %/0.99 %、白边残留 13.6 %/13.9 %，men1scus 1.41 %/5.8 %；1:1 目视无光晕。详见 `docs/superpowers/specs/2026-11-09-replicate-matting-backends-design.md` §10。
- 修掉的真 bug：`--accept-api` 未进 CLI 选项白名单；部分模型必须走 `version` 端点（否则 404）；新账号 6 次/分钟限流需要按 `Retry-After` 重试；API 路径超时误用 300 s（应为 schema 的 900 s）。
- 顺带修掉：`entrypoint` 的 `sys.stdout/stderr` 可能为 `None` 的类型收窄、TUI 参数编辑器的数值比较（字符串值会 TypeError）、TUI 模型描述里 `task` 为 `None` 时的拼接崩溃、`postprocess_service` 计算目标尺寸时的 Pyright 收窄告警。

## 常设规则：跑完就删 Salad 容器组

- **规则**：任何一次用到 Salad 的验收/真跑结束后，立刻删除容器组，否则按秒计费不停。
  `imagen deploy remove --vendor salad --name <组名> --salad-key-ref env:SALAD_API_KEY --salad-org cyanchulise --salad-project default --accept --yes`
- **核对**：`GET /organizations/cyanchulise/projects/default/containers` 返回空列表；
  Modal 侧用 `imagen deploy remove --vendor modal …` 停应用。
- **现状（2026-11-09）**：`imagen-worker-acc` 已在本次会话删除；Salad 容器列表为空；Modal app 处于停止状态。Replicate 托管抠图不产生 Salad 资源。
