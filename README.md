# Imagen

<p align="center"><img src="assets/imagen-title-catgirl.png" alt="Imagen project artwork" width="240"></p>

**Generate, edit or process images in the terminal. You and your coding agent share the same CLI and TUI sessions.**

<!-- README-I18N:START -->
**English** · [中文](README.zh-CN.md)
<!-- README-I18N:END -->

[Install](#install) · [Quick start](#quick-start) · [TUI and CLI](#tui-and-cli-at-a-glance) · [Troubleshooting](#troubleshooting) · [What's new](#whats-new)

| I want to | Start here |
| --- | --- |
| Convert or compress media | [Resize images, map alpha, convert animations and trim video](#convert-compress-and-resize-images) |
| Work on a file | [Local processing](#local-postprocessing) · [Upscaling and restoration](#optional-upscaling) · [Cutouts](#local-matting) · [Watermarks](#watermark-removal) |
| Create an image | [Configure endpoints](#configure-endpoints) · [Generate and edit](#generate-and-edit) · [Batch requests](#batch-requests) |
| Continue earlier work | [Sessions and saved images](#sessions-turns-and-artifacts) · [Check a job](#jobs) |
| Automate a workflow | [Agent skills](#agent-skills) · [Agent interface](#machine-interface) |
| Use a remote GPU | [Connect to a worker](#remote-gpu-endpoints) · [Deploy on Modal or Salad](#deploying-the-worker-modal-or-salad) |

> [!NOTE]
> Imagen runs the workflow on your machine. Generation and editing send prompts and required images to the endpoint you configure, and that endpoint may charge you. Local post-processing is experimental; model runtimes and weights are optional, separate downloads.

## Install

Requires **Python 3.12+**. For the TUI and local processing, install both extras. The last command opens the workbench. Skip it if you want to try the [offline file example](#quick-start) first:

```bash
uv tool install "imagen-cli[tui,postprocess]"
imagen --version
imagen tui
```

Alternatively, use pipx:

```bash
pipx install "imagen-cli[tui,postprocess]"
```

`tui` installs Textual; `postprocess` installs local processing dependencies. Omit the extras for the base CLI. Neither extra installs model runtimes or weights.

<details>
<summary>Update an existing installation</summary>

Check for updates, then explicitly install with the tool that owns this copy:

```bash
imagen update
imagen update --install
```

The installer recognizes `uv tool` and pipx. A checkout or plain pip installation gets a manual upgrade instruction instead of an automatic install.

</details>

<details>
<summary>Run from a source checkout</summary>

```bash
uv sync --extra tui --extra postprocess
uv run --no-sync imagen tui
```

Or install the checkout into an existing virtual environment:

```bash
python -m pip install '.[tui,postprocess]'
imagen tui
```

Keep any selected extras in later `uv sync` commands. Development checks are listed under [Development](#development).

</details>

## Quick start

### 1. Explore without an endpoint

**Try a file offline.** With `postprocess` installed, open a terminal in a folder containing `photo.png`. Choose an unused output name and run:

    imagen transform --file photo.png --op invert --to out.png

Open `out.png` to see the inverted colors. The original stays intact. No API key or model download is needed. Imagen may initialize the workspace database, but this command adds no images to it. For more operations, see [Local postprocessing](#local-postprocessing).

**Explore the workbench.**

```bash
imagen help
imagen ops
imagen schema generate
imagen tui
```

These commands don’t send image-generation requests. In the TUI, use `?` for shortcuts, `v` for profiles, and `l` to switch language. Previewing saved images needs a truecolor terminal; files can also be opened in an external viewer.

### 2. Configure an endpoint and plan an image

The example below assumes an **already running** OpenAI-compatible Images endpoint at `http://127.0.0.1:8000/v1`. Replace the URL and default model with values your endpoint supports; Imagen does not start a server. Use [Gemini native](#gemini-native) for Google's protocol. For NovelAI, see [configuration and Vibe approval](#novelai-compatible-tested).

Supply your key through the environment, then save its reference rather than the secret itself:

```bash
imagen profile set local \
  --provider openai \
  --family images \
  --base-url http://127.0.0.1:8000/v1 \
  --model-default gpt-image-2.5-sunburst \
  --credential-ref env:IMAGEN_API_KEY

imagen session create sketchbook --agent
```

Set `IMAGEN_API_KEY` securely before execution. Write `request.json` using the returned session ID:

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

`generate` and `edit` execute immediately by default and may incur charges. This example previews offline:

```bash
imagen generate --input-json request.json --dry-run --agent
```

To generate the image, run once without `--dry-run`. For separate approval, choose [plan-only mode](#review-the-plan) instead. `--async` explicitly queues work. `batch submit` requires `--yes` after batch authorization.

## What you can do

Browse and work with images in the terminal, or let a coding agent use the same workspace through structured JSON commands. Both interfaces keep the same sessions, plans, jobs, and saved artifacts, so you can inspect and continue each other's work.

Connect an OpenAI-compatible Images endpoint, Gemini native `generateContent`, or a NovelAI-compatible `generate_image` endpoint for generation and editing.

For local transforms, restoration, upscaling, and matting, pass `--file` to write a new image without changing the original. Add `--store` to save the result in the workspace. `compare --file a.png --second-file b.png` returns metrics only. To create a contact sheet, repeat `--files` for each input: `sheet --files a.png --files b.png --to sheet.png`.

- **Move between people and agents.** Review in the TUI, automate with CLI/JSON, and resume the same sessions from either interface.
- **Choose when to run.** Execute directly, preview offline with `--dry-run`, or request separate approval with `--plan-only`. Unknown outcomes are never retried automatically.
- **Keep image work together.** Browse, fork, export, compare, and make contact sheets from saved artifacts and their provenance.
- **Process locally.** Use ordinary transforms or the separate model-processing page for restoration and upscaling. Large processing asks for budget confirmation first. For these operations, `--file` keeps the result outside the workspace database unless you add `--store`.
- **Remove watermarks on explicit terms.** Inspect first, keep the source, and confirm the pipeline license and any image upload before a run.
- **Automate with explicit boundaries.** Discover commands through JSON Schema, use bundled agent skills, and run authorized batches or local background jobs.

Help, errors, and TUI text support English and Simplified Chinese. JSON keys, status names, and command identifiers stay the same.

<p align="center"><img src="assets/screenshots-0.1.10/imagen-tui.png" alt="Imagen TUI workspace with a saved session and image preview" width="960"></p>

*Local sample from the project artwork. Screenshots were exported from the actual CLI and headless TUI on 2026-10-28 (v0.1.10); no generation endpoint was called.*

## How it fits together

```text
generate / edit   → execute → job + artifact → postprocess / compare / sheet
  --dry-run       → offline preview
  --plan-only     → review → approve → execute
  --async         → queue → worker
```

A **session** groups creation attempts (**turns**) and saved images (**artifacts**). A **plan** freezes the request and digest for review; a **job** records execution. These records live in the local workspace, independently of which interface you use.

## TUI and CLI at a glance

Dedicated pages cover everyday image work. `:` opens the command palette; CLI-only workflows can also be reached there where supported, rather than through their own page.

The workbench has Import and Save as buttons. More (or `F10`) opens the remaining actions, including cache cleanup, export, image deletion and help; narrower terminals move editing and processing buttons into this menu. In forms, Tab / Shift+Tab move between fields and Enter operates the focused control. Use the submit button or Ctrl+Enter to submit the whole form. Confirmations default to No.

| Task | TUI | CLI |
| --- | --- | --- |
| Browse sessions and images | session list, preview, `[` / `]` | `session list`, `session show`, `asset show` |
| Generate / edit | `g` / `m` | `generate`, `edit` |
| Approve / execute / retry a plan | plan page: `a`, `enter`, `r` | `plan approve`, `plan execute`, `plan retry` |
| Postprocessing | `t` selects locations, `L` edits the pipeline, `M` adds models, `P` edits parameters | `ops`, `transform`, `image batch`, `compare`, `sheet` |
| Model restoration / upscaling | `u` → choose input (Local / Library) → choose output location → model studio; `s` manages runtimes and weights | `superres run`, `superres models`, `superres install`, `superres fetch`, `superres benchmark`, `superres doctor` |
| Local matting / cutouts | transform page preset; `s` lists the model | `matting run`, `matting models`, `matting install`, `matting fetch`, `matting doctor`, `transform --preset '抠图贴纸 (Cutout Sticker)'` |
| Watermark inspect / remove | command palette; no dedicated page | `watermark identify`, `watermark metadata`, `watermark visible`, `watermark erase`, `watermark invisible`, `watermark all`, `watermark classify`, `watermark resample`, `watermark batch`, `watermark video ...`, `watermark status` |
| Remote GPU job | command palette; artifact model processing → Run | `remote ...`, `superres run` / `matting run` / `watermark ... --remote NAME` |
| Open image / folder | `o` / `O` | `asset open [--folder]` |
| Open a local file / save a copy | `i` → pick a file → copy the original to the current session or choose an operation; `S` saves a copy | `session import-image` for explicit import, `asset save` |
| Fork / export / delete session | `f`, `e`, `x` | `session fork`, `session export`, `session delete` |
| Delete image | `d` | `session remove-artifact`, `asset delete` |
| Profiles and endpoint models | `v` | `profile ...`, `models ...`, `providers` |
| Cache audit / purge | `c` | `cache audit`, `cache purge` |
| Agent skills | More actions → Agent skills; scope and destination selectors | `skills ...` |
| Jobs / batches / worker | command palette (`batch submit` confirms before dispatch); no dedicated pages | `job ...`, `batch ...`, `worker ...` |
| Help / language | `?`, `l` | `help`, `schema`, `--zh`, `--en`, `language` |

<details>
<summary>CLI help screenshot</summary>

<p align="center"><img src="assets/screenshots-0.1.10/imagen-cli.png" alt="Imagen CLI command help" width="960"></p>

Command help for `generate`. Run `help` and `schema` for the current parameter list.

</details>

## Configure endpoints

Profiles keep an endpoint, model defaults, and a credential reference. This build can execute **OpenAI Images** (`openai` / `images`), **Gemini native** (`gemini` / `generate_content`), and **NovelAI-compatible** (`novelai` / `generate_image`). Other adapter definitions are not executable routes in this build and are refused during planning. The configured endpoint still determines model availability and accepted parameters.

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

Credential references:

- `env:NAME` reads an environment variable.
- `keyring:SERVICE` reads the operating-system keyring.
- `private:NAME` reads Imagen's private store in the workspace.

To import a key file into the private store without echoing it:

```bash
imagen profile secret local --key-file ./key.txt
```

Do not put credentials in command arguments, request files, or session exports.

Models are declared per profile:

```bash
imagen models refresh --profile local   # fetch from the endpoint
imagen models add --profile local --id model-id
imagen models list --profile local
imagen models use local --id model-id   # set the profile default
```

In the TUI, press `v` to manage profiles. Protocol, official endpoint, catalog path, and model are selection-first; choose **Custom / manual input** to reveal a text field. Saved custom values are preserved. Generation and edit forms let you choose a saved profile and its models.

<p align="center"><img src="assets/screenshots-0.1.10/imagen-tui-providers.png" alt="Providers panel listing a local profile" width="960"></p>

### Image size and quality

Each route uses its own geometry fields:

| Route | Request fields | Example |
| --- | --- | --- |
| OpenAI Images | `size`; quality under `provider_params.quality` | `"size": "1536x1024"`, `"provider_params": {"quality": "high"}` |
| Gemini native | `aspect_ratio`, `image_size`; no `size` field | `"aspect_ratio": "16:9"`, `"image_size": "2K"` |

Put these fields in the creation JSON alongside `prompt` and `count`. Accepted sizes and quality values depend on the model. Gemini accepts one image per request and uppercase `K` tiers; unsupported parameters are rejected during planning. Use `imagen schema generate` for field descriptions and the endpoint's documentation for actual availability.

### Gemini native

Use `gemini` / `generate_content` for Gemini native requests, not the OpenAI Images protocol:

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

Custom HTTPS gateways are supported with a base URL ending in `/v1beta`; plain HTTP is limited to the supported loopback gateway addresses. The adapter sends `x-goog-api-key` and uses `models/{model}:generateContent` for generation and image editing. `nano-banana-2` is also accepted as a gateway model alias, including provider-prefixed IDs; actual availability depends on the gateway. Native continuation context is stored privately and can be restored for later edits. Gemini does not support masks in this adapter.

`--models-path` is independent of the generation protocol. New CLI/TUI profiles default to `/v1/models`; Google's native catalog needs the explicit `/v1beta/models` above. A gateway may instead use `/v1/models` even when generation uses `/v1beta`. The path replaces the base URL's path on the same origin: `https://gateway.example/v1beta` plus `/v1/models` becomes `https://gateway.example/v1/models`. Full external URLs, query strings, and fragments are not accepted. Old profiles without this setting retain `base_url + /models`.

Gemini catalog parsing prefers `models[].name`; only when `models` is absent does it accept `data[].id`. An empty native list is kept empty. No alternate-path request or generation retry is sent automatically. The catalog lists model IDs; confirm generation support with the endpoint or its documentation.

Use `"profile": "gemini"` in the [generation or edit request](#generate-and-edit). Model discovery sends credentials only with `--send-credential`; the TUI fetch button explicitly sends the selected credential to the configured endpoint.

### NovelAI-compatible (tested)

Offline tests cover the CLI, TUI, request format and reference workflows. Check model availability with your endpoint before execution.

Use `novelai / generate_image` for text-to-image, single-image img2img, Vibe inspiration,
and precise character or character-and-style references. Model capabilities must be declared;
they are not inferred from model names. Parameters are validated without adding tags or negative
prompts, substituting models/samplers, or silently clamping values.

```bash
imagen profile set novelai --provider novelai --family generate_image --base-url https://images.example.test/prefix --model-default USER_SELECTED_MODEL --credential-ref env:IMAGEN_API_KEY
imagen schema generate
imagen schema vibe plan
```

Configuration and schema inspection are offline. Supply an HTTPS API root, not a full route:
`/prefix` becomes `/prefix/ai/generate-image` or `/prefix/ai/encode-vibe`. Keep credentials
in the referenced environment variable. Bearer is the default; `novelai_options.auth_mode:
"x-api-key"` selects X-API-Key instead. Model discovery needs an explicitly configured catalog
path. There are no credential-bearing probes, host fallbacks, or automatic retries.

Img2img requires exactly one primary `inputs` image, no mask, and explicit strength/noise.
Ordered `references` and aligned `reference_options` select Vibe or precise guidance;
these roles are not interchangeable, and Vibe/precise mixing is refused. Precise references
record deterministic fit/pad transformations. This build accepts only `count: 1` for NovelAI.
Use either top-level `size` or `provider_params.width` and `provider_params.height`, not both.

Encoded Vibe has a separate approval: `vibe plan`, review, then `vibe execute --digest`.
Encoding may be charged separately; pricing is unknown. Status only observes. Exact cache
matches bind endpoint/profile, source hash, model, and extraction settings. Encoded bytes stay
private and are not portable exported assets. Raw mode is only for documented raw-reference
servers. Encoding consent covers only preparation. Ordinary generation runs immediately when requested.

Vibe encoding defaults to the official JSON contract: base64 `image`, `model`, and
`information_extracted`, with a binary response including HTTP 201. For a gateway that documents
multipart encoding, explicitly set `novelai_options.vibe_encoding_transport: "multipart"` in
profile set JSON, profile add TOML, or the TUI profile editor. This sends one validated `image`
file with its detected MIME type and ordinary `model` / `information_extracted` form fields.
Generation remains JSON; multipart-only generation servers are unsupported. There is no hostname
inference or automatic fallback. Changing transport invalidates prepared approvals and cache
reuse, so prepare and approve again. Existing default JSON identities need no cache migration.

Inspect actual returned counts and seed metadata. Unknown completion may already be charged;
queue recovery never resends or prepares automatically. A new attempt needs duplicate-cost review.
Inpainting, streaming previews, tag suggestions, Director Tools augmentation, upscaling endpoints,
account/subscription management, balance tracking, price tables, and automatic cost optimization
are not supported. No live or paid service verification is claimed.

See the [complete CLI workflow and JSON examples](src/imagen_cli/bundled_skills/imagen/references/novelai.md).
The TUI uses the same typed controls and separate preparation plan, execute, and status commands.

## Generate and edit

One prompt can use several images. Press `g` in the TUI and paste image paths into the prompt, press `F6` to paste a clipboard image, or add files and current-session images. Use `Ctrl+↑↓` to reorder and `Del` to remove. Adding an image switches to edit. Press `m` to start with the selected image. `count` sets the number of outputs.

For independent provider requests, [preview each child](#batch-requests) in a distinct session before authorizing the batch. To process files separately on your machine, use `image batch` for a pipeline or `image export --directory` for conversion. Use `sheet` for a contact sheet.

### Two images, one edit

Assume an existing `poster` session and `studio` OpenAI profile. Write your prompt and attach each file in order. Quote paths with spaces. This example previews only. Omit `--dry-run` to execute once:

```bash
imagen edit --session poster --profile studio --model gpt-image-2 \
  --prompt 'Place the subject from image 1 on the background from image 2.' \
  --input 'first image.png' --input background.png \
  --count 1 --dry-run --agent
```

`--input` also accepts `file:` and `artifact:` sources. OpenAI and Gemini accept PNG, JPEG and WebP images. Inline prompts may appear in shell history and process listings. For private text, replace `--prompt '…'` with `--prompt-file prompt.txt` using a protected file, or use `--prompt-stdin`.

Like `edit`, `generate` with `--input` flags runs an edit immediately on the same route. Add `--dry-run` for a preview and check `data.plan.operation`. To queue an image edit, use `edit --async` explicitly.

JSON requires explicit prefixes and rejects `generate` with primary inputs. To preview the same request from JSON, save this as `edit.json` and run `imagen edit --input-json edit.json --dry-run --agent`:

```json
{
  "schema_version": 1, "operation": "edit", "session": "poster",
  "profile": "studio", "model": "gpt-image-2",
  "prompt": "Place the subject from image 1 on the background from image 2.",
  "inputs": ["file:first image.png", "file:background.png"], "count": 1
}
```

Each entry can be `file:<path>` or `artifact:art_<32 hex>`. `openai/images` accepts up to 16 primary images. On `gemini/generate_content`, Gemini 3 series and `gemini-nano-banana-2.1` accept up to 14. For `gemini-2.5-flash-image`, 3 is a recommendation, not a cap. The schema allows 100, but endpoint support varies. `novelai/generate_image` edits require exactly one primary image, with `references` separate. If a limit blocks the request, ask before changing inputs or routes.

### Review the plan

`--dry-run` saves a plan and stages files offline. Stop there for a preview. To hold an edit for separate approval instead, use `--plan-only`:

```bash
imagen edit --input-json edit.json --plan-only --agent
```

Check the session, prompt, source order (`data.plan.input_hashes`), endpoint, model, output count and cost. Use the returned ID and digest to approve and execute that plan once:

```bash
imagen plan show PLAN_ID
imagen plan approve PLAN_ID --digest PLAN_DIGEST
imagen plan execute PLAN_ID
```

<p align="center"><img src="assets/screenshots-0.1.10/imagen-tui-plan.png" alt="Plan screen showing approve, execute, retry and cancel" width="960"></p>

This plan was created offline in a local workspace and left unapproved. `a` approves, `enter` executes, and `r` creates a new plan after a failure.

Rules that matter:

- One execution sends at most one creation request.
- An approval is consumed by execution and cannot be reused.
- An unknown outcome is not retried automatically. Inspect the job first.
- An unknown cost is not recorded as zero.
- `plan execute` may incur a provider charge.
- A failed request can be retried with `plan retry`, which creates a new plan; it does not reuse the old approval.

`--async` queues real work. Check and authorize the full queue before starting a worker:

```bash
imagen generate --input-json request.json --async
imagen worker start
imagen worker status
imagen worker recover
```

`--wait` waits for completion instead of returning as soon as the job is queued.

Submitting a single request in the TUI runs it immediately. The optional plan screen supports approve (`a`), execute (`enter`), and retry (`r`).

## Sessions, turns, and artifacts

A session groups turns and artifacts. A turn is one attempt. An artifact is a saved image with provenance.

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
<summary>CLI plan and session output</summary>

<p align="center"><img src="assets/screenshots-0.1.10/imagen-cli-plan.png" alt="CLI plan show output with the approve command" width="760"></p>

<p align="center"><img src="assets/screenshots-0.1.10/imagen-cli-session.png" alt="CLI session show output" width="760"></p>

</details>

Artifacts can be inspected, opened, or deleted:

```bash
imagen asset show art_...
imagen asset open art_...
imagen asset open art_... --folder
imagen asset save art_... ./copy.png
imagen asset delete art_...
imagen session remove-artifact ses_... art_...
```

Orphaned managed files can be reclaimed:

```bash
imagen asset gc                 # dry-run, lists unreferenced artifacts
imagen asset gc --plan DIGEST --yes
imagen cache audit
imagen cache purge --plan DIGEST --yes
```

`asset delete` removes the artifact entity and its local file. `session remove-artifact` detaches the image from a session and, by default, reclaims the file when no other session references it. `session import-image` copies an external image into a session as a new artifact without changing the source file. This is the explicit opt-in for storage; one-off local processing uses `--file` instead and stores nothing. `asset save` writes a verified copy to a new path and never replaces an existing file. Soft-deleting a session frees its name for reuse; exports and imports remap identities, and exports do not include private credentials.

TUI equivalents: `n` creates a session, `f` forks the current turn, `e` exports, `x` deletes with Yes/No confirmation, `d` removes the current image, `o` / `O` open the image or folder, `i` opens a file for you to choose an operation, `S` saves a copy, and `c` opens cache cleanup. In the cache page, review the list and click Purge (or press `p`), then answer Yes/No. The app checks the confirmed list before deleting; if the list changes, it refreshes and asks you to confirm again. Cleanup results and any failed items remain visible. CLI cleanup still uses `--plan ... --yes`.

## Jobs

```bash
imagen job get job_...
imagen job wait job_... --timeout 600
imagen job fetch job_...
imagen job reconcile job_...
imagen job cancel job_...
```

- `job get` reads persisted facts.
- `job wait` observes local state within a bound; it does not poll the provider.
- `job fetch` saves inline images or safely downloads a result from a persisted response. It never regenerates.
- `job reconcile` checks local staging and restores images.
- `job cancel` stops local observation and requests termination for locally owned work where supported.

## Batch requests

Preview each child separately. Only after authorization for the whole batch, including uploads and possible charges, pass the required `--yes` to `batch submit`:

```bash
imagen batch submit --input-json requests.json --yes
imagen batch get bat_...
imagen batch wait bat_... --timeout 600
```

`requests.json`:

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

Give every child its own distinct session: `batch submit` resolves each child's session reference (by ID or name) and refuses the batch offline before planning or dispatching if two children resolve to the same session ID (for example, one using `ses_...` and another using that session's name). Children succeed or fail independently. A partial failure does not re-run the whole batch; plan a new request only for the children that definitively failed. If a child's outcome is unknown, inspect that job before deciding. Judge a child by `data.summary.state`, then `job get`, then `session show` (`data.turns[].publication_state`): a saved job is not proof the session published it. If submission fails without a batch ID, check the original sessions with `session show` and `job get` before resubmitting. Some requests may already have been sent.

`batch submit` itself does not accept `--dry-run`; to preview children before submitting, run `imagen generate --input-json child.json --dry-run` (or `edit`) per child. `--dry-run` does not dispatch to a provider, but it is not read-only: it still writes the frozen plan to the workspace and stages any `file:` inputs, so pass an isolated `--workspace` when previews must not write.

`batch submit --yes` sends real requests without another prompt. The TUI asks for confirmation before dispatch.

## Convert, compress and resize images

In `imagen tui`, press `i` (Import) to open a file, then choose what to do with it. Opening a file doesn't add it to the library. **Local** means files on disk. **Library** means the current session only. If there's no current session, select one or explicitly create one before saving there.

The CLI won't ask where to save. For a new file, use `--file` and `--to`. No session is needed.

```bash
imagen image export --file photo.png --format webp --percent 50
imagen image export --file photo.png --to small.jpg --max-percent 50
imagen image export --file photo.png --to preview.jpg --width 1200 --quality 90 --max-bytes 200000
imagen image export --directory originals --recursive --to previews --format webp --max-edge 1600
```

The first command halves both dimensions and writes `photo.imagen.webp`. The second caps file size at half the original. Choose either `--max-percent` or `--max-bytes`. Both lower quality only. If the target is too small, reduce the dimensions or raise the cap. A single width or height keeps proportions. `--max-edge` only shrinks.

To save a single image or video to the library, replace `--to` with `--store --session SESSION_ID --format FMT`. Use the current session's existing ID. For a library source, replace `--file PATH` with `--artifact ARTIFACT_ID`. Directory exports, PDF and QOI require local output.

```bash
imagen image export --file photo.png --store --session SESSION_ID --format webp
imagen image export --artifact ARTIFACT_ID --to copy.png
imagen video export --file clip.mp4 --store --session SESSION_ID --format mp4
imagen video export --artifact ARTIFACT_ID --to sample.gif
```

Image export corrects orientation and strips metadata. For an unchanged copy use `asset save`. Choose PNG or WebP to keep alpha, or `--alpha extract` for a grayscale mask. JPEG and BMP default to white.

For GIF, animated WebP or APNG, use `imagen image export --file clip.gif --animated --to clip.webp --loop 0` or replace `--animated` and `--loop 0` with `--frame 0` to extract the first frame.

In **More**, choose **Export image / batch** for alpha mapping, frame timing and size limits, or **Export video / GIF** to trim, mute or transcode. Video needs local `ffmpeg` and `ffprobe` with `fd:` support. For example:

```bash
imagen video export --file clip.mp4 --to preview.gif --start 0.25 --duration 1 --max-edge 480 --fps 10
imagen video export --file clip.mp4 --to small.webm --percent 50 --crf 32 --mute
```

Video output formats are MP4, M4V, MOV, MKV, WebM and GIF. Lower `--crf` means higher quality. The first audio track is kept by default except for silent GIFs.

Keep input and output directories separate. Agents can add `--agent` and check `data.items` on `partial_success`. Retry only failed files with new names. See the [export reference](src/imagen_cli/bundled_skills/imagen-assets/references/image-export.md) for formats and sizing options.

## Local postprocessing

Press `i` to pick a local file. You can copy the original into the current session or choose an operation without importing it. **More → Process external file** also offers a choice of operations.

In the `sheet` form, enter comma-separated paths or a JSON array in `files`. This disables the saved-image checklist. Clear `files` to use the checked images again.

Postprocessing is experimental. The CLI and TUI share one catalog, and every description states what the method does, what may change, and what may be lost.

<p align="center"><img src="assets/screenshots-0.1.10/imagen-tui-transform.png" alt="Transform preset browser" width="960"></p>

<p align="center"><img src="assets/screenshots-0.1.10/imagen-tui-params.png" alt="Cropped guided_smooth parameter editor" width="760"></p>

The parameter screenshot is a cropped `guided_smooth` form. Browse presets with a live preview, tune parameters, then apply. Applying to a stored artifact saves a new artifact.

```bash
imagen ops                                  # catalog
imagen ops --op guided_smooth               # one operator
imagen ops --preset 'Anti-AI Organic' --verbose  # recipe details
imagen transform --file photo.png --preset 'Pixel Art'
imagen transform --file photo.png --op 'guided_smooth:radius=4,epsilon=0.001,strength=0.5'
imagen transform --file photo.png --op invert --to out.png
imagen transform --file photo.png --op invert --store --session sketchbook
imagen compare --file a.png --second-file b.png
imagen sheet --files a.png --files b.png --to sheet.png
```

The catalog covers smoothing, line extraction, tone and color adjustment, periodic-frequency suppression, resizing, contact sheets, and image comparison. Some operations follow guided filtering, weighted least squares, or Local Laplacian methods; variants and approximations are labeled.

What each transform may change:

- Smoothing can remove fine lines.
- Sharpening can amplify noise.
- Frequency suppression can delete intentional halftone patterns.
- Difference metrics report numbers; open the images to judge the result.

For local `transform`, `superres run` and `matting run`, `--to PATH` writes a new file from either source. Without `--to`, `--file PATH` writes a sibling `<stem>.imagen<ext>` unless you specify `--store --session SES`, which saves only the result in that session. An artifact input without `--to` produces a new artifact. Imagen never overwrites an existing file.

`compare` returns metrics only, whether you supply two files or two artifact IDs. For `sheet`, repeat `--files` for each input file or use `--artifacts` for stored images.

`Metadata Cleanup` (`--preset 'Metadata Cleanup'` or `--op strip_metadata`) applies EXIF orientation, re-encodes, and drops EXIF, XMP, IPTC, C2PA and PNG text chunks; the ICC color profile is kept. PNG-to-PNG output keeps the exact pixels. It does not remove pixel-level watermarks such as SynthID. The result is a new file or artifact and the source stays untouched.

Press `t` to combine filters, upscaling and matting, or `u` for the model shortcut. Choose input and output separately. **Local** is the default; **Library** uses the current session only. `F4` opens path or preset helpers. Compose up to 20 steps with `A`, `Ctrl+↑↓` and `Del`. Model previews are illustrative. Review each model before execution.

```bash
imagen image batch --directory input --to processed --preset Film --recursive
imagen transform --file photo.png --op 'rl_deblur:sigma=1.2,iterations=6' --to sharp.png
imagen video export --file clip.mp4 --to smooth.mp4 --interpolate --fps 30 --temporal-denoise --deflicker
imagen watermark synthid --file photo.png
imagen remote inspect worker
```

Use `derain` for short bright streaks and `desnow` for small flakes. For old photos try `scratch_repair`, `defade`, then `colorize` for split toning. `dereflect` reduces localized white glare. `inpaint` interpolates a rectangle and `portrait_retouch` smooths an ellipse. Their centers `x,y` and dimensions are fractions of the image.

`object_segment` selects connected colors near `seed_x,seed_y`. `stereo_depth` takes rectified side-by-side views and maps distances using `focal_px`, `baseline_mm` and `max_depth_mm`. Black marks unreliable matches.

**InstructIR**: install `ai-torch`. Put `im_instructir-7d.pt` and `lm_instructir-7d.pt` from [InstructIR](https://huggingface.co/marcosv/InstructIR/tree/faa7dcfaa04721d7e0e52d4dbef2abb5f5b5d07a) and `model.safetensors` from [BGE Micro v2](https://huggingface.co/TaylorAI/bge-micro-v2/tree/3edf6d7de0faa426b09780416fe61009f26ae589) in the same folder. After reviewing both MIT licenses, use `imagen transform --file photo.png --op 'instructir:model_dir=/models/ir,task=derain,accept=true' --to clean.png`. Tasks: `denoise`, `derain`, `dehaze`, `deblur`, `lowlight`.

**Generative repair**: open `t`, choose Generative repair with `M`, edit with `P`, and browse paths with `F4`. Install torch, diffusers, transformers and safetensors in the runtime and prepare a trusted [SD 1.5 Inpainting](https://huggingface.co/stable-diffusion-v1-5/stable-diffusion-inpainting) Diffusers directory including its safety checker and configs. After reviewing and accepting the model license, set `accept` to `true`, save this as `repair.json`, then run `imagen transform --file photo.png --to repaired.png --pipeline repair.json`.

```json
[{"op":"generative","params":{"mode":"inpaint","model_dir":"/models/sd15-inpaint","mask":"mask.png","prompt":"continuous blue sky","strength":0.85,"steps":25,"seed":42,"feather":3,"accept":false}}]
```

`inpaint` and `remove` need a matching 8-bit grayscale mask. White edits, black protects, feathering stays inside. `restore` accepts an optional face mask. Omit `mask` for `redraw`, `upscale` (2×), and `outpaint` (provide at least one positive margin in pixels: `left`, `right`, `top`, `bottom`). Inference uses at most 768 pixels on the long edge. Generated features may differ from the original. Use PNG and avoid subsequent global filters to preserve protected pixels.

`instance_labels` numbers disconnected regions matching the seed color, up to 255 instances with zero for background. Save as PNG. `hdr_pair` merges aligned short and long exposures side by side, separated by `stops` EV, and tone maps the result to a half-width SDR image.

For frame-by-frame video upscaling before resizing, install the model and review its license, then run `imagen video export --file clip.mp4 --to large.mp4 --superres realesrgan-x4plus-anime --backend cpu --temporal-sr --accept`. `--temporal-sr` blends static detail across frames. Output uses a constant frame rate (source average by default) and keeps the first audio track.

Use separate batch input and output folders. Keep `.imagen-batch` receipts and repeat the same command to reuse verified results by input content and effective parameters. Install model weights separately. Anime upscaling options include `apisr-rrdb-x2` and `apisr-grl-x4`; high-resolution matting uses `birefnet-hr-matting`.

SynthID reports start unchecked and never upload automatically. With permission, check in [Gemini](https://support.google.com/gemini/answer/16722517) and record the result with `--observation detected`, `not_detected` or `inconclusive`. Metadata removal does not establish watermark removal.

Reuse registered endpoints. `remote inspect` lists unresolved jobs in this workspace offline. `remote status` refreshes capabilities. `remote remove` only forgets the registration; it does not stop billing. Stop only authorized resources and confirm shutdown at the provider.

In the ordinary studio, press `p` to edit parameters and `enter` to apply them. In the model studio, filter models by ACG or restoration, preview the original, check output dimensions, and adjust the backend, tile size, overlap and timeout. Stored artifacts support foreground and background runs. External files run synchronously with the same license and budget confirmations. Press `s` to manage local weights and runtimes. Downloading weights and confirming each run are separate steps.

### Blocking, background jobs, and progress

`transform` and `superres run` wait for completion by default. `--wait` selects the same behavior explicitly. Start the worker before using `--async`; the command then returns a job ID while processing continues in the background.

```bash
imagen transform ARTIFACT_ID --op 'resize:scale=2' --wait
imagen worker start
imagen transform ARTIFACT_ID --op 'invert' --async
imagen superres run ARTIFACT_ID --model realesrgan-x4plus --accept --async
imagen job get JOB_ID
imagen job wait JOB_ID --timeout 900
imagen job cancel JOB_ID --scope local
```

Starting a worker also runs any queued generation requests. Review that queue before starting it. Local jobs keep their input, destination session, parameters, and result; `session show` lists both generation and processing outputs, including older results.

CLI progress appears on stderr in an interactive terminal. JSON returns one final result; JSONL includes progress events. The TUI shows the same processing stages: ordinary pipelines count completed steps, model inference counts completed tiles, and loading/encoding/saving use an activity indicator. Remote generation shows observable stages rather than an estimated percentage. Completed background outputs appear in the TUI automatically.

Local processing has two adjustable limits. The deadline adapts to the image size and the selected operators; set `IMAGEN_POSTPROCESS_TIMEOUT` (seconds, `0` disables it) or write `"postprocess_timeout_seconds"` in `config.json` to replace it. For one run, `--timeout` on `transform`, `superres run`, and `matting run` accepts finite numbers from `0` to `86400` seconds, including fractional seconds (for example `--timeout 1.5`) and `0` to disable the deadline, while wait/execute commands (`job wait`, `batch wait`, `plan execute`) require a positive whole integer. The working-memory cap defaults to 2 GiB; set `IMAGEN_POSTPROCESS_MEMORY_MB` (MiB, `0` removes the cap and its confirmation prompt) or `"postprocess_memory_mb"` in the same file, which lives in the platform user config directory for `imagen-cli`. Above the cap, a run asks for confirmation instead of failing silently.

The processing timeout stops that computation. A `job wait` timeout only stops waiting; the job continues. Local cancellation stops queued or running processing without saving a partial image.

If processing exceeds the default pixel or working-buffer budget, Imagen reports the dimensions and memory risk and asks whether to continue; the default is cancel. Non-interactive CLI calls return `approval_required`. After explicitly accepting the risk, repeat the same request with `--budget-approval DIGEST` from that response. Approval is bound to the source contents and processing parameters; changing either requires a new confirmation. Memory or timeout can still fail the request after approval.

## Optional upscaling

For small images, [MambaIR v1](https://huggingface.co/cguoh/MambaIR) runs at the original size on a local or worker CPU. Remote workers must report readiness for the selected model. Install the `ai-torch` extra and review the Apache-2.0 weights before fetching them. Choose `mambair-denoise-25` for Gaussian color noise or `mambair-jpeg-30` for JPEG luminance artifacts. The CPU scan is slow on large images.

```bash
imagen superres run --model mambair-denoise-25 --backend cpu --file noise.png --to clean.png
imagen superres run --model mambair-jpeg-30 --backend cpu --file low.jpg --to repaired.png
```

<details>
<summary>Separate model-processing and local-model pages</summary>

<p align="center"><img src="assets/screenshots-0.1.10/imagen-tui-models.png" alt="Dedicated model-processing page" width="960"></p>

After pressing `u` and choosing the input and output location, you'll see the model studio. This preview uses a local sample image.

<p align="center"><img src="assets/screenshots-0.1.10/imagen-tui-model-manager.png" alt="Local model manager showing weights not downloaded" width="960"></p>

`s` opens local model management. No weights were downloaded and no model was run for these captures. Some license labels are truncated in the table; use `imagen superres models` and the source license notes for full details.

**Redistributing weights:** Imagen CLI ships without model weights. Before sharing original weights or converted ONNX files, check the terms from both the original author and the converter. Include any required attribution, copyright notices and license text. For example, the [SPANV2 challenge repository](https://github.com/Amazingren/NTIRE2026_ESR) lists MIT but gives no separate redistribution terms for the weights. Confirm permission with the rights holder before sharing them.

</details>

List local models and their licenses without downloading anything:

<img src="assets/screenshots-0.1.10/imagen-cli-superres.png" alt="Upscaling models and licenses" width="760">

```bash
imagen superres models
```

After choosing a model and reviewing its source and weight license:

```bash
imagen superres fetch --model realesrgan-x4plus --accept
imagen superres benchmark --artifact ARTIFACT_ID --model realesrgan-x4plus
```

Install the optional runtime and the selected weights in one explicit step
(the command previews until `--accept` is given):

```bash
imagen superres install --model realesr-animevideov3
imagen superres install --model realesr-animevideov3 --accept
```

Install the runtime alone by leaving `--model` out (the first command only previews):

```bash
imagen superres install --backend cpu
imagen superres install --backend cpu --accept
```

The command targets the running ImagenCli virtual environment, never system Python.
Choose `cuda` or `openvino` explicitly for those distributions; conflicting ONNX runtime
packages are refused, not silently removed. GPU drivers are not installed. Restart
ImagenCli after installation. In a uv-managed source checkout, keep `--extra ai-onnx`
(or the selected backend extra) in subsequent `uv run`/`uv sync` commands.
The TUI command palette exposes the same backend and acceptance choices.
Before trusting a backend for a full image, `imagen superres doctor --backend cuda` runs one tile on a 32×32 sample and reports which provider actually ran. It proves the backend, not output quality.

Run upscaling or same-size restoration through the dedicated model-processing command (file-first by default; pass an artifact ID or add `--store --session` when you want a stored artifact):

```bash
imagen superres run --file photo.png --model realesrgan-x4plus
imagen superres fetch --model film-degrainer --accept
imagen superres run --file photo.png --model film-degrainer
imagen superres fetch --model dejpg-srformer-light --accept
imagen superres run ARTIFACT_ID --model dejpg-srformer-light
```

Existing `transform --op superres:...` scripts remain compatible. The separate entry uses the same execution and budget-confirmation path; like `transform`, it accepts `--file`/`--to` for file-first runs and `--store --session` to file the result.

Film-Degrainer by tika is listed as CC0-1.0. DeJPG_SRFormer_light by Helaman is
CC BY 4.0: retain attribution and indicate changes. These are community ONNX
conversions by notaneimu, not official exports. Sources and license notes appear
in `imagen superres models`; neither model enlarges the image or guarantees improvement.

Anime and cel content has two upscaling choices:

```bash
imagen superres install --model realesrgan-x4plus-anime --accept
imagen superres install --model realesr-animevideov3 --accept
```

Both are BSD-3-Clause. `realesr-animevideov3` targets cel animation frames and
flat color areas; its pinned ONNX export records the upstream digest and
reference tensors. Deterministic ACG cleanup does not need a model download:

```bash
imagen transform ARTIFACT_ID --preset "ACG 赛璐璐轻修复 (ACG Cel Cleanup)"
imagen transform ARTIFACT_ID --op 'chroma_denoise:radius=2,strength=0.8'
imagen transform ARTIFACT_ID --op 'edge_antialias:radius=1,strength=0.6'
imagen transform ARTIFACT_ID --op 'cel_banding_reduce:strength=0.4'
```

Downloaded weights are staged, checked against a pinned SHA-256 digest, and only then published into the weights directory. Failed or mismatched downloads leave no usable weight behind.

Imagen installs the upscaling runtime and weights only when you run the install command and accept the license. Source and weight licenses are granted separately, so read the weight license before downloading. The model generates new detail when it reconstructs texture, and that detail may differ from the source image.

## Local matting

Local matting predicts an alpha channel and writes a new RGBA file with `--to` or a new RGBA artifact with `--store --session SES`. The source stays intact. Both `sticker_outline` and `background_blur` require an alpha channel and reject ordinary RGB images.

```bash
imagen matting models
imagen matting install --model birefnet-lite --accept
imagen matting run --file photo.png
imagen matting run --file photo.png --provider local --to cutout.png
imagen transform --file photo.png --preset '抠图贴纸 (Cutout Sticker)'
```

`s` lists both model families in one table, with a Family column. The shipped default is `birefnet-lite`: an MIT-licensed BiRefNet_lite ONNX export with a 1024×1024 input. It holds soft edges on hair and fur for illustrations and photographs alike. Weights are never bundled; each entry is pinned to a SHA-256 and downloaded only with `--accept`.

### Cutouts come from three families

| Family | How | Runs on | Where the image goes | Cost |
|---|---|---|---|---|
| Local | `imagen matting run --provider local` | this machine (`--backend cpu/cuda/openvino`) | never leaves the machine | weights, downloaded once |
| Your own worker | `imagen matting run --provider remote --remote NAME --accept-remote DIGEST` | the container you built (Salad, Modal, any endpoint) | your endpoint | you pay the compute |
| Vendor API | `imagen matting run --provider api --model owner/name --accept-api DIGEST` | Replicate | **api.replicate.com** | the vendor bills each run |

One `--provider local|api|remote` selector names where the work runs. Omitting it keeps the previous inference: a vendor `owner/name` model implies `api`, `--remote` implies `remote`, anything else is `local`. The three paths are strictly mutually exclusive: `--provider remote` requires `--remote NAME` (and a stored artifact; it returns `validation_error` instead of falling back to local), and combining `--provider local`, `--provider api`, or an `owner/name` model with `--remote`, or an explicit local `--backend` with an API model, returns `validation_error` without dispatching. Files use `--provider local` (or `api`).

```bash
imagen matting models                                    # local and hosted, with a backend column
imagen matting run --file photo.png --provider api --model sprited/birefnet-toonout    # prints the digest, uploads nothing
imagen matting run --file photo.png --provider api --model sprited/birefnet-toonout --accept-api DIGEST --to cutout.png
```

`sprited/birefnet-toonout` is the default hosted model: ToonOut, an MIT-licensed BiRefNet fine-tune for anime and line art. `sprited/birefnet` exposes the official variant set (this command always uses `variant=general`, `precision=fp32`, `output_format=cutout`), `men1scus/birefnet` is the most-used packaging, and `m-kunz/birefnet_portrait` is portrait-tuned. `sprited/birefnet-video` is listed but not implemented.

The token is read from `REPLICATE_API_TOKEN` (or `--replicate-key-ref`); it never reaches the config file, the artifact database or error output. Nothing is uploaded until `--accept-api` carries the digest of the exact request: source bytes, model and every parameter. A returned image that does not decode, or whose size disagrees with the source, is a failure and publishes nothing.

Non-commercial weights are deliberately absent from the catalog. Bria RMBG-2.0, for example, is CC BY-NC 4.0 and needs a separate commercial agreement, so it is not a drop-in default here.

`--tile 0` uses the model's native input size as the default tile size (large images still run multiple tiles); a positive value overrides the tile size, and `--overlap` keeps tile seams out of hair edges. `--feather` blurs the alpha and `--edge-shift` moves the apparent boundary; both default to `0`.

In the TUI, open the transform page and choose a matting preset; the model picker lists hosted `api:replicate` models beside local weights. Imagen first displays the exact upload destination and per-run billing note with its request digest; the image is sent only after you confirm. API models do not download weights and do not run through the local ONNX pipeline.

On a GPU with little memory the graph's fixed 1024x1024 input can fail to allocate
in fp32; a 4 GB card cannot. `--precision auto` runs fp32 first and, on an
allocation failure, derives a half-precision copy of the pinned weights, caches it
beside them, and retries once. `--precision fp16` goes straight to that path and
`--precision fp32` never falls back. Measured on an RTX 2050: fp32 fails on an
822 MB allocation, fp16 runs, and the alpha differs from the CPU fp32 reference by
at most 3/255 (mean 0.034/255). `imagen matting doctor` reports `precision_used`
and `fp16_cached`.

A matte is a prediction, not a guarantee. Thin strands, glass and semi-transparent material can be judged wrong, and an inaccurate matte leaves background colour on the edge.

## Watermark removal

Except for `watermark resample`, local watermark processing runs in a separate `remove-ai-watermarks` environment. For a single image or video use `--file PATH` or `--artifact ID`. Save a new file with `--to PATH` or save the result in the library with `--store --session ID`. Remote operations require a published artifact. Read-only checks take no destination. Start read-only:

```bash
imagen watermark status
imagen watermark identify ARTIFACT_ID
imagen watermark metadata ARTIFACT_ID
imagen watermark classify ARTIFACT_ID
```

`status` reports whether the isolated environment is ready; `identify` checks C2PA, EXIF, XMP, IPTC, TC260, and visible marks; `metadata` without `--remove` returns the same kind of report and publishes nothing. `classify` reads pixels only: it classifies a photograph or, with `--source`, the likely source pipeline. It is not provenance and does not detect SynthID.

To produce a new image:

```bash
imagen watermark metadata ARTIFACT_ID --remove
imagen watermark visible ARTIFACT_ID
imagen watermark erase ARTIFACT_ID --region 1640,1930,400,100
imagen watermark invisible ARTIFACT_ID --pipeline sdxl-zimage --accept-license
imagen watermark all ARTIFACT_ID --pipeline sdxl-zimage --accept-license
```

- `metadata --remove` strips AI metadata into a copy. It does not remove pixel-level watermarks.
- `visible` removes registered visible marks with a CPU backend (`cv2`, `migan`, or `lama`); `--mark NAME` targets one registered mark and `--sensitivity strict` keeps the high-precision detector gate.
- `erase` removes whatever lies inside each `--region x,y,width,height` box with the same CPU fill backends. Use it for marks the registry does not cover; the box must lie inside the image.
- `invisible` regenerates pixels through an image model to disrupt invisible watermarks such as SynthID-class marks. It needs a GPU, changes fine detail, and lowers fidelity. There is no local SynthID pixel detector, so Imagen cannot certify that a hidden mark is gone.
- `all` runs visible, invisible, and metadata removal in order. It needs the same license confirmation and GPU as `invisible`; when the invisible stage has no signal or no GPU it is skipped and the other stages still run.
- Each pipeline carries its own license (`qwen-zimage`, `qwen21-zimage`, `sdxl-zimage`, `chroma-zimage`); the default is `sdxl-zimage`, the smallest stack. Review it before `--accept-license`. A run estimated above the memory cap returns `approval_required` with a budget digest; repeat the identical command with `--budget-approval DIGEST`.
- `watermark setup --accept` creates the isolated environment with the `visible` extra. Add the extras you need, such as `--extras visible,qwen-zimage` for invisible work, `--extras visible,classify,source-classify` for classification, or `--extras visible,video,diffusion` for video, then restart Imagen. `watermark update --accept` builds and probes a new one, then switches; a failed update keeps the previous environment.

### Downscale, then upscale

`watermark resample` uses super-resolution weights locally or on a registered worker (`--remote NAME`). It does not verify watermark removal. The TUI command palette (`:`) exposes the same command.

```bash
imagen superres fetch --model realesrgan-x2plus --accept
imagen watermark resample ARTIFACT_ID --model realesrgan-x2plus
imagen watermark resample ARTIFACT_ID --backend cuda --factor 0.25
```

`resample` shrinks the image, then rebuilds it with a super-resolution model. That
rewrites pixel statistics, so it attacks pixel-level watermarks rather than a
verifiable signal: **Imagen makes no claim that the watermark is gone**, and the
report always carries `verified: false`.

It runs in-process and needs no `remove-ai-watermarks` environment, no diffusion
model, and no license confirmation beyond the weights you already fetched. Missing
weights are reported with the `imagen superres fetch --model NAME --accept` command
to run. `--factor` is downscale-only (`0 < factor <= 1`) and defaults to `1/scale`,
so the output keeps the source size up to rounding. An odd width or height loses a
pixel, which is why the report always lists `input_size`, `intermediate_size` and
`output_size` instead of leaving the change implicit. The result is always written
as PNG (a JPEG source changes container) and keeps the source's embedded ICC
profile. `--backend cuda` uses the GPU and reports the provider actually used.

### Video

Videos are imported like images with `session import-image`; Imagen stores the container bytes and reads width, height, and media type through `ffprobe`. Install `ffmpeg` and `ffprobe`, then add the `video` extra to the isolated environment.

```bash
imagen session import-image SESSION_ID clip.mp4
imagen watermark video identify ARTIFACT_ID
imagen watermark video metadata ARTIFACT_ID
imagen watermark video metadata ARTIFACT_ID --remove
imagen watermark video visible ARTIFACT_ID --mark auto
imagen watermark video all ARTIFACT_ID
imagen watermark video invisible ARTIFACT_ID --noise-std 0.15
```

- `video identify` reads container provenance and stable visible marks without writing anything.
- `video metadata --remove` remuxes with stream copy; it does not transcode video or audio.
- `video visible` scans the complete sequence and removes a mark only when it repeats at a stable position. When no mark matches, it writes no artifact.
- `video all` removes a stable visible mark and verified AI metadata, and always produces an output. `--include-invisible` adds the lossy VAE regeneration profile.
- `video invisible` regenerates pixels with one noise field shared across frames. It changes resolution, frame rate, and detail. There is no public local SynthID decoder, and the audio watermark is reported as unverified.
- Video work follows the same rule as images: the source artifact stays untouched; a new artifact is published.

### Directory batches

```bash
imagen watermark batch ./images --mode visible --to ./images_clean
imagen watermark batch ./images --mode all --accept-license --to ./images_clean
imagen watermark video batch ./videos --mode all --to ./videos_clean
```

Image batch modes are `visible`, `metadata`, `all`, and `invisible`; video batch modes are `all`, `visible`, and `metadata`. The output directory must be outside the source directory and empty, so an existing file is never replaced. A per-file failure is reported in `data.report.errors` and does not abort the run. Batches write plain files rather than managed artifacts, so they create no session/artifact records and no per-run budget digest; image `all` and `invisible` still require `--accept-license`.

## Remote GPU endpoints

Inference defaults to local. Register an existing Modal or Salad endpoint with a worker token reference (Salad Gateway also needs `--gateway-credential-ref env:SALAD_API_KEY`), or sign in with the official Colab CLI and register an **existing** session. `remote colab` takes no credentials, creates no runtime and installs nothing. Both names must match `[a-z][a-z0-9-]{0,31}`. See [worker requirements](deploy/README.md#existing-workers-and-colab).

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

`remote add` probes `/v1/meta` and stores nothing if the probe fails. Keep secrets out of arguments; use `env:` or `private:` references. For image `invisible`/`all`, confirm license (`data.license` → `--accept-license`), then budget when capped (`data.budget.digest` → `--budget-approval DIGEST`), then the upload itself (`data.job_digest` → `--accept-remote DIGEST`). Review the destination and rerun the identical command, retaining every flag already added.

Single-video `identify`, `metadata`, `visible`, `all` and `invisible` also require upload approval, even for inspection. Directory batches remain local. Use stored artifacts and worker-installed models, not hosted API model IDs. Selecting a registered target in the TUI opens settings; it does not authorize a transfer.

Inspect and recover recorded jobs with `remote jobs list`, `remote job get`, `remote job resume`, `remote job retry-interrupted`, and `remote job cancel`. `resume` re-reads a queued, running, or succeeded job; `retry-interrupted` reuses the same digest only for an interrupted job. An `unknown` outcome is recorded, not retried automatically. `--max-seconds` bounds polling for queue and shared-volume endpoints; a sync endpoint answers within its own short limit.

Matting also runs on a registered worker. The image must have been built with matting enabled (`IMAGEN_MATTING=1`, the default); `/v1/meta` reports `capabilities.matte`, and a worker without it fails instead of falling back:

```bash
imagen matting run ARTIFACT_ID --remote worker --accept-remote DIGEST
```

`--remote-gpu T4` requires the existing notebook to report a T4. Imagen checks the registered GPU when planning and checks again before upload. An unknown or mismatched model stops the request. Omit the flag to accept any model. In the TUI command form, select a remote to see its provider's choices. The list shows supported names, not live availability. Selecting one never provisions or switches hardware.

For remote `qwen-zimage` and `qwen21-zimage`, the TUI and JSON (`data.warnings`) flag estimates above the GPU's total VRAM. With `--cpu-offload`, check available host RAM too.

## Deploying the worker (Modal or Salad)

The repository ships one worker image with two deployment targets: `deploy/modal_app.py` for Modal and `deploy/salad/` for SaladCloud. These files are not packaged in the wheel, so deployment runs from a checkout; [deploy/README.md](deploy/README.md) covers the Modal secret, GPU sizing, and verification, and [deploy/salad/README.md](deploy/salad/README.md) covers queue mode.

```bash
modal deploy deploy/modal_app.py
imagen remote add modal --endpoint https://WORKSPACE--imagen-worker-web.modal.run --credential-ref env:IMAGEN_WORKER_TOKEN
imagen remote add salad --endpoint https://GROUP.salad.cloud --credential-ref env:IMAGEN_WORKER_TOKEN --gateway-credential-ref env:SALAD_API_KEY
```

Salad's Container Gateway requires the extra `--gateway-credential-ref env:SALAD_API_KEY`; the worker's own bearer token stays in `--credential-ref`. Publishing an image or creating cloud resources is outward-facing, so do it only after explicit authorization.

`imagen deploy` manages both control planes from the checkout. `deploy status` is read-only and reports readiness, the registered remote, and drift warnings; `deploy update` prints a plan and needs `--accept`. Renaming a Salad group is create-then-delete in a single invocation: preview first, get separate consent for creating the new group and for deleting the old one, then pass `--accept --yes` together. Both flags must be present before it starts, there is no second confirmation after readiness, and the old group is deleted once the new one answers `/readyz`. Credentials accept `env:NAME` or `private:NAME`; `imagen deploy secret set --name NAME --key-file PATH` stores one privately and prints only its reference. Every Salad command needs `--salad-org` and `--salad-project`, either on the command line or as `deploy.salad.organization` and `deploy.salad.project` in `config.json`.

To request hardware in `deploy update`, add `--modal-gpu L4` for Modal or `--salad-gpu RTX-3090` for Salad. Check `remote status NAME` after deployment to see what the worker actually reports.

```bash
imagen deploy status --vendor salad --name imagen-worker-3090 --salad-key-ref env:SALAD_API_KEY --worker-token-ref env:IMAGEN_WORKER_TOKEN --salad-org ORGANIZATION --salad-project PROJECT
imagen deploy update --vendor salad --name imagen-worker-3090 --image ghcr.io/nekoccn/imagen-worker:0.1.34 --salad-key-ref env:SALAD_API_KEY --worker-token-ref env:IMAGEN_WORKER_TOKEN --salad-org ORGANIZATION --salad-project PROJECT --accept
```

Build the two images explicitly, and push with a registry login when the package is private:

```bash
imagen deploy build --tag 0.1.34 --image ghcr.io/nekoccn/imagen-worker:0.1.34 --accept
imagen deploy build --tag 0.1.34 --image ghcr.io/nekoccn/imagen-worker-queue:0.1.34 --image-target salad-queue --base-image ghcr.io/nekoccn/imagen-worker:0.1.34 --salad-queue-worker-url-ref env:SALAD_QUEUE_WORKER_URL --accept
imagen deploy build --tag 0.1.34 --image ghcr.io/PRIVATE/worker:0.1.34 --push --registry-user-ref env:REGISTRY_USER --registry-password-ref private:registry-password --accept
```

`--image-target worker` builds the base worker; `--image-target salad-queue` builds the Salad queue image on top of it and needs the vendor Queue Worker URL, which is never baked in from a public URL. The registry password reaches `docker login` on stdin and is redacted from error output. `--matting-runtime gpu` installs the CUDA build plus the pip CUDA/cuDNN wheels instead of the CPU-only runtime.

A push also rewrites the manifest so every layer carries the OCI media type. Docker's legacy builder labels its own layers with the Docker type on top of an OCI base image, and Modal's unpacker rejects that mixture with `unsupported mediatype`; the rewrite changes only the label, not the layer bytes.

`deploy remove` deletes a Salad container group or stops the Modal app. It is the dedicated deletion command (a Salad rename also deletes the old group, see above), so it needs both `--accept` and `--yes`; on Salad it reads the group first, so a mistyped name fails instead of silently reporting success:

```bash
imagen deploy remove --vendor salad --name imagen-worker-3090 --salad-key-ref env:SALAD_API_KEY --salad-org ORGANIZATION --salad-project PROJECT --accept --yes
imagen deploy remove --vendor modal --modal-token-id-ref env:MODAL_TOKEN_ID --modal-token-secret-ref env:MODAL_TOKEN_SECRET --accept --yes
```

## Agent skills

Give the agent your images and describe the result. It uses the attachments directly, without asking you to type paths or convert them to IDs. A direct request for one image is enough, even with multiple inputs or unknown cost. The agent uses your chosen provider or the session provider, asks only if neither resolves it, and never switches providers on its own. Batch submission and Vibe encoding require separate consent.

```bash
imagen                                   # terminal launcher: workbench, skills, or help
imagen skills                            # unified interactive skill manager
imagen skills install                    # scope → agents → skill subset → review
imagen skills update                     # same workflow; updates existing copies
imagen skills uninstall                  # same workflow; safe removal by default
imagen skills list --no-interactive       # direct status, without prompts
imagen skills install imagen --scope global --target claude-code
imagen skills update imagen --scope global --target claude-code
```

In a human terminal, `imagen skills` offers Status, Install, Update, and Uninstall. Bare subcommands enter the same workflow at the scope step. Choose project or global scope, agent destinations, and a subset of `imagen`, `imagen-assets`, and `imagen-batch`. The review shows exactly which operation, scope, skills, and directories will be affected, followed by an equivalent CLI command.

- Numbered action/scope/review menus accept Enter for the shown default. In checklists, arrows move, Space toggles, `a` toggles all, and Enter accepts the selected entries. `b` goes back and `q` cancels. No files change before the review is accepted. Empty selections cannot silently choose a different target.
- Safe mode is the default. Override mode requires typing `overwrite` for install/update or `remove` for uninstall. It applies only to managed copies; unmanaged directories and symlinked paths remain protected. Canceling or going back at confirmation preserves local edits.
- The initial scope is project. The shared `universal` target and detected agent directories start selected; all bundled skills start selected. Global scope only offers agents that support it. Inspect the displayed destination paths, especially when agent-specific environment variables override them.
- Explicit skill options remain supported and do not open the full wizard. An interactive install/update/uninstall without `--target` still offers the agent checklist. Use repeated `--target` or `--target all`, positional skill names or repeated `--skill`, and `--scope global` (or `--global`).
- Without a terminal, with `--no-interactive`, or with machine output, no prompts appear. Existing subcommands retain their defaults: project scope, `universal` target, all bundled skills, and no force. Bare `skills list` in scripts still inspects both scopes. `imagen skills` itself requires a human terminal; scripts must name a subcommand. Bare `imagen` still prints help outside an interactive terminal.
- `skills update` uses the skills bundled with the installed CLI; it does not upgrade the CLI package. Missing copies show an install command. Repeat install reports existing copies and points to update; repeat update/uninstall is safe. Explicit CLI `--force` retains its existing meaning; removing modified managed skills additionally requires `--yes`.

In the TUI, open **More actions → Agent skills** or choose `skills` in the command palette. Select a scope, use Space to check agent targets, then highlight a skill. Press `i` to install, `u` to update, `d` to uninstall, or `r` to refresh. Clearing all targets disables changes. Uninstalling requires confirmation. Discarding local edits requires a separate confirmation, which supplies `--yes` for forced removal.

For project-only targets, specify the scope when checking status, for example `imagen skills list --scope project --target promptscript --agent`.

The command palette keeps invalid values editable, including invalid execution options such as timeout.

The interactive launcher and TUI cover common image and provider workflows, but are not a universal replacement for every CLI option. Machine formatting (`--agent`, `--output json/jsonl`) and unattended execution (`--no-interactive`) stay explicit. Choose an image workspace from the `imagen` launcher or pass `--workspace`; bulk JSON batch input and advanced deployment settings retain their CLI/schema interfaces and command-palette forms.

## Machine interface

`--agent` returns one JSON envelope; `--output json` does the same; `--output jsonl` emits events.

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

JSON keys, status names, and identifiers are identical in English and Chinese. Only human-readable message text follows the interface language.

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | succeeded, accepted, approved, or planned |
| 2 | validation error or unsupported capability |
| 3 | authentication or permission error |
| 4 | not found |
| 5 | conflict |
| 6 | wait timeout, unknown outcome, or approval required |
| 7 | failed, save failed, or canceled |
| 8 | safety refusal |
| 9 | partial success |

`imagen schema COMMAND` returns the input, data, and event schemas. `imagen help --agent` returns the command index and the calling rules.

## Data and privacy

Sessions, plans, jobs, managed images, cache, and private credentials live in the workspace, by default under the user data directory. Use `--workspace PATH` to point commands at another workspace.

- Generation and editing send the prompt and required inputs to the endpoint you configured. Its retention, logging, and billing policies apply.
- Session exports exclude private credentials.
- Provider errors are reduced to safe categories; raw response bodies stay out of human output.
- Unknown creation outcomes wait for you to inspect the job; Imagen sends no automatic retry.
- Operations that produce an image write a new file or artifact and leave the source untouched. For local file inputs, saving the result in the workspace requires `--store`. `compare` returns metrics only.
- Model weights download only after you accept the license.
- Elevation runs only after an interactive confirmation.

## Language

English is the default for help, human output, errors, and the TUI.

```bash
imagen --zh help                  # Chinese for one command
imagen --en help                  # force English
export IMAGEN_LANG=zh-CN          # current shell only
imagen language zh-CN             # save as the default
imagen language                   # show the saved default
imagen tui
```

`--zh` and `--en` are shortcuts; `--lang en|zh-CN` is the explicit form. A language flag takes precedence over `IMAGEN_LANG`, and only one language selector may be used per command.

`imagen language [en|zh-CN]` writes the default to the platform config directory (`config.json` under the Imagen user config path, readable only by you). The TUI's `l` key saves the same preference, so the choice survives restarts. Precedence is: command-line flag, then `IMAGEN_LANG`, then the saved default, then English.

## Troubleshooting

**`approval_required`.** With `--plan-only`, review the plan, run `plan approve` with its digest, then `plan execute`. For oversized local processing, review the budget report and repeat the same request with `--budget-approval DIGEST`; that digest is its own confirmation, separate from a generation-plan approval.

**`unknown` outcome.** Do not rerun the request. Use `job get` and, when a response was persisted, `job fetch` or `job reconcile`.

**The model is missing.** Run `models refresh --profile NAME`, or declare it with `models add --profile NAME --id MODEL`.

**The endpoint rejects edit or a parameter.** Capability depends on the provider and model. Check `providers`, the model catalog, and the endpoint documentation.

**The TUI preview is unavailable.** Image preview needs a truecolor terminal. The artifact still opens with `o` or `imagen asset open`.

**A skill cannot be uninstalled.** The directory is unmanaged, symlinked, or was modified after installation. Inspect the reported path first. Locally modified managed skills need `--force --yes`; unmanaged directories are never taken over.

**Upscaling fails before inference.** The runtime or weights are missing. For the runtime, run `superres install --backend cpu --accept`. For weights, run `superres models`, then `superres fetch --model NAME --accept` after reviewing the license.

**Watermark commands report a missing environment.** Run `imagen watermark setup --accept` after reviewing the plan, then check `imagen watermark status`. These operations stay in an isolated environment and are never imported into the TUI or CLI process. `watermark resample` is the exception: it runs locally in-process using super-resolution weights.

**Video commands report a missing ffmpeg or dependency.** Install `ffmpeg` and `ffprobe`, run `imagen watermark setup --extras visible,video,diffusion --accept`, then restart Imagen. `video invisible` and `--include-invisible` are lossy and cannot certify SynthID removal.

**A command fails with `permission_denied`.** Check the file permissions and required platform privileges before retrying. Where supported, an interactive terminal offers elevation for the same command, defaulting to No. Machine output modes, `--no-interactive`, and the TUI do not launch UAC; an agent must ask its human before any elevated action.

## What's new

The current release is [v0.1.43](https://github.com/NekoCCN/ImagenCli/releases/tag/v0.1.43).

- **Image export** converts individual images or whole folders. Use `--percent 50` to halve dimensions or `--max-percent 50` to cap the file size at half the original.
- **Animation and video**: map alpha, extract frames, convert GIF, APNG and animated WebP, or trim video in **More → Export video / GIF**.

- **Interactive setup:** start with `imagen`, choose an image workspace or open the workbench and Skills manager.
- **Consistent Skills maintenance:** install, status, update, and uninstall share scope, agent, and subset choices, with review and protected local edits.
- **Recoverable forms:** TUI validation keeps your input; Skills overrides require separate confirmation.

Also available:

- **NovelAI-compatible generation:** text-to-image, single-image img2img, Vibe inspiration, and precise character references in the CLI and TUI.
- **Separate Vibe preparation:** review encoding uploads and possible charges before execution; reuse matching private local encodings.
- **Explicit gateway transport:** Vibe encoding uses official JSON by default, with opt-in multipart for documented gateways. Generation remains JSON.
- **Updated bundled skills:** NovelAI workflows and batch inspection guidance.

NovelAI workflows passed offline tests. Hosted matting, local watermark resampling, and remote-job cleanup remain available.

The watermark workbench also includes:

- **Images:** `watermark identify`, `metadata`, `visible`, `erase`, `invisible`, `all`, and `classify`, with explicit license and memory-budget gates.
- **Video:** `watermark video identify`, `metadata`, `visible`, `all`, and `invisible`, including stream-copy metadata removal and stable visible-mark removal.
- **Batches:** `watermark batch` and `watermark video batch` process a directory into a new, empty output directory without touching the source.
- **Isolated extras:** `watermark setup --extras ...` installs only the dependency groups a task needs, such as `visible,video,diffusion`.

## Roadmap

- **Provider execution:** complete remote asynchronous job handling alongside the local queue and worker.
- **Image quality:** expand evaluation across illustration, photography, and other domains, including visual comparison and user preference. Postprocessing stays experimental until this is complete.
- **Platform support:** verify Windows on physical hardware and improve processing resource controls on Windows and macOS. Size, buffer, and timeout checks leave sandbox-level guarantees for later; Linux address-space limits cap virtual address space only, so RSS and GPU memory can still grow.
- **Language support:** add more interface languages. English is the default; Chinese is available through `--lang zh-CN` or `IMAGEN_LANG=zh-CN`.
- **Parity:** improve dedicated TUI workflows for batch and worker operations; the command palette and local-model management already exist.

## Development

```bash
uv sync --group dev --extra tui --extra postprocess
uv run pytest
uv run ruff check .
uv run mypy src
```

The default test suite is offline. Live provider tests are marked `live` and require explicit authorization and credentials; they are not part of normal development.

Source layout:

| Path | Responsibility |
| --- | --- |
| `src/imagen_cli/cli` | entrypoint, registry, renderers, TUI |
| `src/imagen_cli/application` | planning, execution, artifacts, sessions, postprocessing, skills |
| `src/imagen_cli/domain` | contracts, identifiers, errors |
| `src/imagen_cli/providers` | endpoint adapters |
| `src/imagen_cli/execution` | queues, workers, configured execution |
| `src/imagen_cli/storage` | SQLite, artifacts, private state, workspace safety |

## Contributing

For usage questions or reproducible bugs, [open an issue](https://github.com/NekoCCN/ImagenCli/issues) with the Imagen version, OS, command, and sanitized error. Do not attach API keys, raw provider responses, or private workspace exports. See [Releases](https://github.com/NekoCCN/ImagenCli/releases) for published changes.

Small, focused changes are preferred. Add tests for behavior changes, keep previews offline, and don't add live or paid provider tests without explicit authorization.

## Acknowledgements

Imagen builds on open-source work. These are references to the projects whose behavior it relies on, not an endorsement or affiliation.

- [remove-ai-watermarks](https://github.com/wiltodelta/remove-ai-watermarks) by Victor Kuznetsov (wiltodelta), Apache-2.0: the watermark identification and removal engine. Imagen runs it in an isolated environment; its visible-mark registry, metadata stripping, diffusion pipelines, and video profiles are the upstream authors' work. Report upstream defects upstream.
- [FFmpeg](https://ffmpeg.org/) and FFprobe: video container inspection and remuxing or transcoding. They run as separate executables; the license of your FFmpeg build applies.
- [Textual](https://textual.textualize.io/): the terminal UI framework.
- [Pillow](https://python-pillow.org/): image decoding and encoding.
- [ONNX Runtime](https://onnxruntime.ai/), [OpenVINO](https://docs.openvino.ai/), and [PyTorch](https://pytorch.org/): optional local inference runtimes. Model weights keep their own licenses; check `imagen superres models` before downloading.

## License

Imagen source code is available under the [MIT License](LICENSE). Third-party dependencies, provider services, and model weights are covered by their own terms.
