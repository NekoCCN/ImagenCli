---
name: imagen-assets
version: 1.20.0
description: Use for Imagen sessions, artifact import or export, image conversion, compression, resizing, alpha mapping, animation, video transcoding and trimming, transforms, comparisons, contact sheets, upscaling, matting, image or video watermark work including directory batches, remote GPU workers, or workspace cleanup.
---

# Imagen sessions, local image work, and remote GPU workers

Explain choices, confirmations, and results in the user's language. Keep commands, flags, IDs, and JSON keys unchanged. Check installed `imagen help`/`schema` before using an unfamiliar command.

## Choose the source and destination

For small files, `mambair-denoise-25` (color Gaussian noise) and `mambair-jpeg-30` (JPEG luminance repair) are same-size `superres run` models. Use `--backend cpu` with `ai-torch`. A remote worker must explicitly report `superres:<model>` readiness before upload. Check the pinned Apache-2.0 weights with `superres models --verify`; get consent before fetching. Prefer small crops for CPU scans.

| Task | Start here | Prerequisite or result |
|---|---|---|
| Resume, fork, import, or save | [Sessions and artifacts](#sessions-and-artifacts) | Pin `--workspace DIR` and confirm the exact session and artifact IDs. |
| Convert, compress or resize images, animations or video | [Image export](#image-export) | One file or artifact. Image directories export to disk only. |
| Transform, compare, or make a sheet | [Local processing](#local-processing) | Use the `postprocess` extra. Plain files need no profile or import. |
| Restore or enlarge | [Super-resolution and restoration](#super-resolution-and-restoration) | Check the model task, runtime, and weight license. |
| Make a transparent cutout | [Matting](#matting) | Choose local inference, hosted API, or your worker before any upload. |
| Inspect or remove watermarks | [Image](#watermark-inspection-and-removal), [video](#video-watermarks), or [directory](#directory-batches) | Use a file or artifact locally, a published artifact for remote runs, a separate empty output folder for batches. |
| Continue an existing job | [Local job](#local-jobs) or [remote GPU job](#remote-gpu-endpoints) | Inspect the recorded ID before starting anything new. |
| Free storage | [Reclaim disk space](#reclaim-disk-space) | Preview candidates and confirm the exact list. |

### Several images

- **Show together:** use `sheet` with repeated `--files` for a contact sheet, or `compare` for metrics. Neither needs a provider.
- **Process separately:** use `image batch` for one local pipeline per file or `image export --directory` for conversion and resizing. Keep inputs and outputs in separate directories.
- **Combine by prompt:** use [one ordered edit](../imagen/SKILL.md#one-ordered-edit). Resolve supplied images yourself. Don't ask users to type paths or convert files to IDs. Attach each with `--input` in prompt order. OpenAI and Gemini accept PNG, JPEG and WebP. `count` selects outputs. Use the chosen provider or session default. Ask which provider only if unresolved. Never switch providers.
- **One requested image:** `generate` and `edit` execute immediately without another approval or cost question, even with multiple inputs or unknown cost. Use `--dry-run` for previews, `--plan-only` for separate approval, `edit --async` for an explicit edit queue request.
- **Independent provider requests:** use `imagen-batch` with a distinct session per child. Only use `batch submit --yes` after authorization for the whole batch. For an existing provider job, return to `imagen` for recovery.

### Before running

- Prefer plain files for one-off work. `transform`, `superres run`, and `matting run` take `--file`; `sheet` takes repeated `--files`. Choose an unused `--to PATH` or expect a sibling `<stem>.imagen<ext>`. If it already exists, choose another name. Never overwrite the source.
- The CLI won't prompt for a destination. Prefer `--file` and `--to`. Only store a result when requested, using `--store --session SESSION_ID` with the current session's exact ID. Never create a session implicitly. Use `session import-image` only to import the original. `compare` only returns metrics.
- Before paid asset processing, downloads, dependency installs, deletion or forced overwrites: get authorization for that specific action, show the destination and cost facts available, and treat `null` cost as unknown, not free. Never print credentials or read secret files to find a key.
- For image outputs, open the actual file or artifact and report its real path. Command success alone doesn't verify appearance.
- `unknown`, `outcome_unknown`, or `accepted_maybe=true` means stop creating and inspect the recorded job (`job get`, `job reconcile`, `batch get`, `remote job get`). Never resubmit, regenerate, or open a new session to bypass uncertainty.

## Sessions and artifacts

Find the session first. Check `data.artifacts` in `session show` for the intended image, including generated, transformed, model, and sheet outputs. Check `available` and `path` before opening or copying. Missing files can still have records.

```bash
imagen session list --agent
imagen session show ses_... --agent
imagen session resume ses_... --agent
imagen asset show art_... --agent
imagen asset open art_... --agent
imagen asset save art_... ./copy.png --agent
```

`asset save` writes a verified copy of the **specified artifact** to a new path. Picking an external file without importing it doesn't give it an artifact ID. Never substitute the session's last image. Use the exact file path for local processing or, with consent, import and check the returned ID.

Choose the relevant operation below. `session import-image` copies a file without changing it. Session ZIP exports omit credentials and private storage; importing a ZIP remaps IDs and resolves duplicate names.

```bash
imagen session fork ses_... --from-turn trn_... --name branch --agent
imagen session export ses_... --to backup.zip --agent
imagen session import backup.zip --agent
imagen session import-image ses_... photo.png --agent
```

**Deletion requires approval for the exact target and consequences.** `session delete SES --yes` logically deletes a session and frees its name. `session remove-artifact SES ART` / `session remove-image SES ART` unlink an image and by default can delete its bytes when the last live reference disappears, even without `--purge`. `asset delete ART` / `asset remove ART` permanently remove the record and local file.

## Image export

Use `image export` locally. It corrects orientation and strips metadata. Use `asset save` for an unchanged copy. For animations choose `--animated` or a single `--frame`. For [video export](references/image-export.md#video-export) and single images, choose `--file PATH` or `--artifact ARTIFACT_ID`. For library output replace `--to PATH` with `--store --session SESSION_ID --format FMT`.

```bash
imagen schema image export --agent
imagen image export --file photo.png --format webp --percent 50 --agent
imagen image export --file photo.png --to small.jpg --max-percent 50 --agent
imagen image export --artifact ARTIFACT_ID --to copy.png --agent
imagen image export --file photo.png --store --session SESSION_ID --format webp --agent
imagen image export --directory originals --recursive --to previews --format webp --max-edge 1600 --agent
```

In the TUI, **Import** (`i`) first asks for a local file. Copy the original into the current session or choose an operation without importing it. **More → Process external file** also offers a choice of operations. See the [export reference](references/image-export.md) for codecs, sizing and recovery.

Check exit code, `ok`, `status`, `data` and `error`. Verify the output path, dimensions and bytes. On `partial_success`, keep successful files and inspect `data.items` for failures before retrying individual sources.

## Local processing

Use `t` for postprocessing, `L` for ordered steps and `M` for local models. `F4` opens path and preset helpers. Preview is illustrative for model steps. Use `transform --pipeline` with a JSON file, or `--pipeline=-` for stdin. Keep credentials and download consent out of reusable recipes.

```bash
imagen transform --file photo.png --op 'rl_deblur:sigma=1.2,iterations=6' --to sharp.png --agent
imagen image batch --directory input --to processed --preset 'Film' --recursive --agent
imagen video export --file clip.mp4 --to smooth.mp4 --temporal-denoise --deflicker --interpolate --fps 30 --agent
```

Other filters: `soft_shadow`, `alpha_decontaminate`, `color_regions`, `light_curve`, `side_window`, `derain`, `desnow`, `dereflect`, `scratch_repair`, `defade`. `colorize` applies split toning, `inpaint` interpolates a rectangle, `portrait_retouch` smooths a selected ellipse, `object_segment` selects a connected region and `stereo_depth` needs a calibrated side-by-side stereo pair. Video `--superres realesrgan-x4plus-anime` runs an installed model frame by frame at constant fps. Add `--accept` only after explicit license consent.

Use `image batch` for local files with one preset, op or pipeline, not for paid creation. Use disjoint directories. Retain `.imagen-batch` receipts; matching inputs and effective settings reuse verified outputs. Inspect failed and skipped items. Install weights separately before batch runs.

Use `instance_labels` for numbered, disconnected regions matching the seed color (PNG, up to 255). `hdr_pair` takes aligned short and long exposures side by side and outputs tone-mapped SDR at half the width. For video `--temporal-sr` requires `--superres` and stabilizes static details across upscaled frames.

### Diffusion repair

For non-generative restoration use `instructir` with `ai-torch`, a local `model_dir` containing both InstructIR 7D `.pt` files and BGE Micro v2 `model.safetensors`, and `task=denoise|derain|dehaze|deblur|lowlight`. Verify both MIT licenses and set `accept=true` only with consent. TUI: `M` selects the model, `P` edits the task, `F4` chooses its directory.

Use `transform --file photo.png --to repaired.png --pipeline repair.json --agent`. In the TUI choose `t`, `M`, Generative repair, then `P`. `F4` browses the model folder and mask. Supply a trusted SD 1.5 Diffusers folder with safetensors, tokenizer, scheduler, feature extractor and safety checker. Requires torch, diffusers, transformers and safetensors. Never fetch weights implicitly. Set `accept` to true only with explicit license consent for this run.

```json
[{"op":"generative","params":{"mode":"inpaint","model_dir":"/models/sd15-inpaint","mask":"mask.png","prompt":"continuous blue sky","strength":0.85,"steps":25,"seed":42,"feather":3,"device":"auto","accept":false}}]
```

`inpaint` and `remove` need a same-size 8-bit grayscale mask. White edits, black protects. `restore` optionally uses a face mask. `redraw` edits the entire image, `upscale` doubles both dimensions, and `outpaint` requires at least one positive pixel margin (`left`, `right`, `top`, `bottom`). Omit the mask for those three. `negative_prompt` describes unwanted details. Inference uses at most 768 pixels on the long edge. Generated details, including facial features, can differ from the original. For exact protected pixels use PNG and avoid later global filters.

Pick one example per task. For `transform`, choose exactly one source (artifact ID or `--file`) and one recipe (`--op`, `--pipeline`, or `--preset`). Look up keys and parameters with `imagen ops`. `--op` takes one operator with inline parameters.

```bash
imagen ops --agent
imagen ops --op pixelate --agent
imagen transform --file photo.png --op pixelate:scale=4 --agent
imagen transform --file photo.png --op invert --timeout 1.5 --agent
imagen transform --file photo.png --preset RECIPES_KEY --to out.png --agent
imagen transform --artifact ARTIFACT_ID --op invert --to inverted.png --agent
imagen compare --file a.png --second-file b.png --agent
imagen compare --first art_a --second art_b --agent
imagen sheet --files a.png --files b.png --to sheet.png --agent
imagen sheet --artifacts art_a,art_b,art_c --columns 3 --agent
```

- Local `transform`, `superres run` and `matting run` accept `--to` for either source. With `--file`, `--store --session SESSION_ID` alone saves the result without a sibling file. Add `--to` only if the user wants both copies. File mode runs in the foreground. For stored work, see [local jobs](#local-jobs).
- `compare` is **metric-only**: it writes no output file (needs the postprocess extra and equal dimensions; the result carries `psnr`/`ssim`/`identical` plus dimensions). Do not try to open a compare "output".
- `sheet` accepts 1 to 100 distinct sources. Never mix `--files` with `--artifacts`. Repeat `--files` for local images. Use `--to FILE.png` for local output or `--store --session SESSION_ID` for the library. Without a destination, files default to a sibling of the first file and artifacts default to a new library item. `--columns`, `--cell`, and gaps determine dimensions.
- For an artifact sheet, use published IDs. If the inputs share zero or several live sessions, pass `--session SESSION_ID` with the real ID, not a name. Exactly one shared live session allows automatic selection.
- Post-processing is experimental: do not claim better perceptual quality from metric changes.

## Super-resolution and restoration

Anime: `apisr-rrdb-x2`, `apisr-grl-x4` (Xenova ONNX exports; review the original weight terms separately). Same-size models: `overexposure-compact`, `underexposure-compact`, `skin-contrast`. For soft alpha at 2048 input use `birefnet-hr-matting` (MIT, PinkPixel ONNX). Always inspect the selected endpoint and weight availability first.

`superres run` supports upscaling and same-size restoration. Models with scale 1 include `film-degrainer`, `dejpg-srformer-light`, `overexposure-compact`, `underexposure-compact` and `skin-contrast`. Check the catalog task, scale, source and license. Resampling requires a model with scale greater than 1.

```bash
imagen superres models --agent
imagen superres doctor --backend cuda --agent
imagen superres install --backend cpu --agent
imagen superres fetch --model realesrgan-x4plus --accept --agent
imagen superres run --file photo.png --model USER_SELECTED_MODEL --backend cpu --tile 256 --overlap 16 --timeout 900 --wait --agent
```

- Installs are two approvals: preview first (no `--accept`), then add `--accept` only after authorization. Backends: `cpu`, `cuda`, `openvino`. Install targets the current venv, refuses system Python and conflicting ONNX packages, and never installs drivers. Restart Imagen afterwards. Installing dependencies does not authorize weight downloads or paid calls.
- `--accept` on `fetch`/`run` authorizes downloading missing weights; already-downloaded weights need no flag. Legacy `transform --op 'superres:model=NAME,...'` still works. Report permission/dependency errors; never pass off resizing as model upscaling.
- `superres doctor` can report `succeeded` and `data.status: ready` with `data.inference: false` when only the runtime is present. Check the weights, then require `data.inference: true` and inspect `data.provider_used` and `data.model`. A tile on a 32×32 sample proves backend execution, not quality.

## Matting

Run matting first in an alpha-dependent chain: `matte` **creates** the alpha channel (the input needs none); `sticker_outline` and `background_blur` consume it. One selector names where work runs: `--provider local|api|remote`, and the three paths compose differently (inferred when omitted: `owner/name` model → `api`, `--remote NAME` → `remote`, otherwise `local`):

- **local**: `--provider local` (or default) with `--file` or a stored artifact; combining with `--remote` returns `validation_error`.
- **api** (hosted): `--provider api --model OWNER/NAME` (or an `owner/name` model, which implies `api`) with `--file` or a stored artifact; combining with `--remote` or an explicit local `--backend` (other than `auto`) returns `validation_error` and dispatches nothing.
- **remote** (your worker): `--provider remote --remote NAME` (or `--remote NAME` with a non-API model) with a stored artifact; files cannot go remote, and `--provider remote` without `--remote NAME` returns `validation_error` (never falls back to local).

Stop immediately if the approval preview names the wrong destination (`data.api` / `uploads_to`) or a route you did not ask for.

```bash
imagen matting models --agent
imagen matting doctor --agent
imagen matting run --file photo.png --provider local --agent
imagen matting run --file photo.png --model birefnet-lite --feather 2 --agent
imagen matting run --file photo.png --model birefnet-hr-matting --to cutout.png --agent
imagen matting run ARTIFACT_ID --agent
imagen matting run ARTIFACT_ID --remote worker --agent
imagen transform --file photo.png --op 'matte:model=birefnet-lite' --agent
```

- **Local setup:** preview without `--accept`. After authorization, use `matting install --model NAME --accept` for runtime and weights or `matting fetch NAME --accept` for weights alone. Check the `ai-onnx` runtime and chosen weights if `matting doctor` reports `inference: false`. Hosted `doctor` checks availability only.
- Hosted models: first run without `--accept-api` to get `data.api_digest` plus the `data.api` upload/cost disclosure (destination `api.replicate.com`, charges apply); show it, ask, then repeat the identical command with `--accept-api DIGEST`. Token comes from `REPLICATE_API_TOKEN`; never print it. Do not mix API models with `--remote` or an explicit local `--backend`. File results stay files unless `--store --session` is given.
- **Edges:** `birefnet-lite` (MIT, BiRefNet_lite export, 1024×1024) is the default for soft hair and fur edges in photos and illustrations. The catalog excludes non-commercial weights. `--tile 0` uses model-sized tiles, possibly several. Use `--overlap` for seams. Leave `--feather` and `--edge-shift` at 0 unless asked to soften or shift the edge. Both `--edge-shift=-0.1` and `--edge-shift -0.1` work.
- Remote matting follows the same digest flow as remote watermark work below (first submission returns `approval_required` with `data.job_digest`; rerun identical with `--accept-remote DIGEST`). The worker image must report `capabilities.matte` true in `/v1/meta`; otherwise rebuild with `IMAGEN_MATTING=1` / `deploy build --matting-runtime gpu`.
- **Memory:** small images may run faster on CPU. Measure with `matting doctor` and require `data.inference: true` for the selected model and backend. Low VRAM may cause an allocation failure or fp16 fallback. `--precision fp16` selects half precision directly. No fixed memory threshold guarantees success.
- Never guarantee a matte: thin strands, glass, and translucency can be judged wrong and leave background colour on the edge.

## Watermark inspection and removal

`watermark synthid` records local media facts and a manual observation, never an automated verdict. Default `unchecked` means no verification. Use [Gemini verification](https://support.google.com/gemini/answer/16722517) only with upload consent. Record `detected`, `not_detected` or `inconclusive` only when the user provides the result for that exact file. Neither metadata stripping nor pixel processing proves erasure or authenticity.

```bash
imagen watermark synthid --file photo.png --agent
```

For a single local image or video prefer `--file PATH`; use `--artifact ID` for a library source. Read-only inspection needs no output. For processing, use `--to PATH` for a new file or `--store --session SESSION_ID` for library-only output. Remote runs require a published artifact and separate approval.

Start read-only. Local inspection and removal need the isolated raiw environment except for `watermark resample`, which uses local super-resolution weights. Check `watermark status` (`data.ready`) first. A missing interpreter means the check couldn't run, never that no mark exists.

```bash
imagen watermark status --agent
imagen watermark identify ARTIFACT_ID --agent
imagen watermark metadata ARTIFACT_ID --agent
imagen watermark classify ARTIFACT_ID --agent
imagen watermark classify ARTIFACT_ID --source --agent
```

Report the findings before choosing a treatment. Processing writes a new artifact. For `--remote`, check the [worker and upload approvals](#remote-gpu-endpoints) first.

```bash
imagen watermark metadata ARTIFACT_ID --remove --agent
imagen watermark visible ARTIFACT_ID --remote worker --agent
imagen watermark visible ARTIFACT_ID --backend lama --mark NAME --agent
imagen watermark erase ARTIFACT_ID --region 1640,1930,400,100 --agent
imagen watermark invisible ARTIFACT_ID --pipeline sdxl-zimage --agent
imagen watermark all ARTIFACT_ID --pipeline sdxl-zimage --agent
imagen watermark resample ARTIFACT_ID --agent
imagen watermark resample ARTIFACT_ID --model realesrgan-x4plus --factor 0.25 --backend cuda --tile 512 --overlap 32 --agent
```

- `identify`, `metadata` (without `--remove`), and `classify` publish nothing. `classify` judges pixels by default; `--source` judges the likely source pipeline. Neither is provenance; neither detects SynthID.
- `metadata --remove` strips AI metadata (C2PA, EXIF, XMP, IPTC, PNG text) into a copy. Pixel-level marks remain.
- `visible` removes registered marks on CPU backends (`cv2`, `migan`, `lama`); `--mark NAME` targets one mark; `--sensitivity strict` keeps the high-precision gate. It also accepts `--remote worker` with the same digest flow as other remote watermark work. `erase` inpaints the `--region` boxes for marks the registry does not cover; each region is repeatable (`--region x,y,width,height`, boxes must lie inside the image), backends are `cv2`/`migan`/`lama`, and `--inpaint-method telea|ns` plus `--dilate N` tune the fill.
- `invisible` regenerates pixels through an image model to disrupt invisible marks such as SynthID-class marks. There is no local SynthID pixel detector, so never claim a hidden mark is verified gone. Regeneration changes detail and lowers fidelity; never call it lossless or an improvement.
- `all` runs visible → invisible → metadata in order, skipping the invisible stage when there is no signal or no GPU.
- `resample` downsamples by `--factor` (default `1/scale` of the chosen `--model`) then reconstructs with super-resolution weights on the selected machine. Choose `--backend`, `--tile`, and `--overlap` as needed. This does not verify removal. Check measured dimensions: rounding can turn 7×9 into 8×8, and a smaller factor deliberately shrinks the output. Never substitute resizing.

### Missing environment or pending approval

1. Check version, capabilities, and memory cap with `watermark status`. Preview the isolated `remove-ai-watermarks` environment with `watermark setup`. Choose `--extras visible`, `visible,qwen-zimage` for the Qwen pipeline, `visible,classify,source-classify` for classification, or `visible,video,diffusion` for video. Only add `--accept` after authorization. Restart and check status again. `watermark update --accept` builds and probes a replacement before switching.
2. For GPU pipelines (`invisible`, `all`), state the chosen license and wait for confirmation before adding `--accept-license`. The default `sdxl-zimage` is the smallest stack. The shared Z-Image face stage loads only on face detection.
3. For `approval_required` with `data.budget.digest`, explain the memory risk. After consent, repeat the identical request with `--budget-approval DIGEST`.

Advanced controls, only as needed: `--tile`, `--tile-size`, `--tile-overlap`, `--cpu-offload`, `--force`, `--strength`, `--seed`, `--humanize`, `--unsharp`, `--controlnet-conditioning-scale`, `--adaptive-polish`, `--text-manifest`, `--fidelity-anchor`, `--max-resolution`, `--max-seconds`.

## Video watermarks

`ffmpeg`/`ffprobe` must be on PATH. Videos enter the workspace with `session import-image`.

```bash
imagen session import-image SESSION_ID clip.mp4 --agent
imagen watermark video identify ARTIFACT_ID --agent
imagen watermark video metadata ARTIFACT_ID --agent
imagen watermark video metadata ARTIFACT_ID --remove --agent
imagen watermark video visible ARTIFACT_ID --mark auto --agent
imagen watermark video all ARTIFACT_ID --agent
imagen watermark video invisible ARTIFACT_ID --noise-std 0.15 --agent
```

- `video identify` is read-only. `video metadata --remove` remuxes with stream copy (no transcode).
- `video visible` needs a mark repeating at a stable position across adjacent frames. A miss publishes nothing, so don't claim cleanup.
- `video all` always writes an output and may add lossy VAE regeneration with `--include-invisible`. `video invisible` shares one noise field across frames and changes resolution/frame rate/detail; it cannot certify SynthID removal, and the audio watermark stays unverified.

## Directory batches

```bash
imagen watermark batch ./images --mode visible --to ./images_clean --agent
imagen watermark batch ./images --mode all --accept-license --to ./images_clean --agent
imagen watermark video batch ./videos --mode all --to ./videos_clean --agent
```

Image modes: `visible`, `metadata`, `all`, `invisible`. Video modes: `all`, `visible`, `metadata`. Output directory must be outside the source and empty; existing files are never replaced. Batches write plain files: no session/artifact records and no budget digest per run; image `all`/`invisible` still need `--accept-license`. Report counts and every error in `data.report.errors`; a per-file failure does not stop the batch.

## Remote GPU endpoints

Prefer existing registrations. `remote inspect` is offline and lists unresolved jobs in this workspace; `remote status` refreshes live capabilities. Reuse the same registration name and job digest. An unknown result is not permission to submit again. Removing a registration does not stop billing. Stop only resources you own with explicit authorization and verify their state at the provider.

```bash
imagen remote inspect worker --agent
```

Default to local. For Colab, ask the user to log in with the official CLI and supply an existing session with a matching worker version, dependencies and weights already installed. Register only with authorization; do not create a runtime or pass credentials. The Colab session name is not an Imagen session ID.

```bash
imagen remote colab notebook --session existing-gpu --agent
imagen remote status notebook --agent
imagen superres run ARTIFACT_ID --model USER_SELECTED_MODEL --remote notebook --remote-gpu T4 --agent
imagen watermark resample ARTIFACT_ID --remote worker --agent
imagen watermark video identify ARTIFACT_ID --remote worker --max-seconds 60 --agent
```

Use `--remote-gpu T4` only when a T4 is required. Read `remote_gpu.x-provider-choices` in the command schema for accepted names, not inventory. Check `gpu_vendor`, `gpu_name` and `gpu_vram_mb` with `remote status`. Imagen verifies the requirement again before upload. If verification fails, stop. Never drop the flag, switch endpoints or provision hardware without consent.

Single-video `identify`, `metadata`, `visible`, `all` and `invisible` follow the upload gate even for read-only inspection. Never send batch directories or hosted API model IDs to workers. Check worker capabilities and licenses first; selection is not approval.

For an existing job, use `remote jobs list` then `remote job get` with the recorded ID. Skip deployment and registration if the intended worker is already available.

Register an endpoint only with user authorization and a credential reference (`env:NAME`). Never read, print, or embed the credential. Replace `worker` in `--remote worker` with the registered name, such as `modal` or `salad`. Salad Container Gateway also needs `--gateway-credential-ref env:SALAD_API_KEY`; the worker bearer stays in `--credential-ref`.

Deployment requires a checkout, not the wheel. Follow `deploy/README.md` (Modal) or `deploy/salad/README.md` (Salad queue mode). Get explicit authorization before publishing images or creating cloud resources. These examples are alternatives, not a script.

```bash
.venv/bin/modal deploy deploy/modal_app.py
imagen remote add modal --endpoint https://WORKSPACE--imagen-worker-web.modal.run --credential-ref env:IMAGEN_WORKER_TOKEN --agent
imagen remote add salad --endpoint https://GROUP.salad.cloud --credential-ref env:IMAGEN_WORKER_TOKEN --gateway-credential-ref env:SALAD_API_KEY --agent
imagen remote list --agent
imagen remote status worker --agent
imagen remote jobs list --agent
imagen remote job get rmt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --agent
```

- `remote add` probes `/v1/meta` and stores nothing if the probe fails.

### Upload approvals

For each `approval_required`, retain all previous flags and repeat the exact request only after the user confirms the next step. Remote matting goes straight to step 3.

1. For image `invisible`/`all`, review `data.license` before adding `--accept-license`. No remote digest exists yet.
2. If capped by `--memory-mb` or settings, review any `data.budget.digest` before adding `--budget-approval DIGEST`.
3. Show the destination, GPU requirement, `data.warnings` and `data.job_digest`. Obtain upload authorization before adding `--accept-remote DIGEST`.

For `qwen-zimage` and `qwen21-zimage`, report estimates above total VRAM and the host RAM risk with `--cpu-offload`. These warnings don't block execution or waive approvals.

```bash
imagen watermark invisible ARTIFACT_ID --remote worker --pipeline sdxl-zimage --accept-license --agent
imagen remote job resume rmt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --agent
imagen remote job retry-interrupted rmt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --agent
imagen remote job cancel rmt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --agent
```

- `resume` observes a queued/running/succeeded job and fetches available output. A sync endpoint must answer inline within its short limit. Queue/shared-volume polling stops at `--max-seconds`.
- `retry-interrupted` **re-uploads the original bytes** under the same digest. Confirm this new submission only for an interrupted job. For `unknown` with no provider identity, stop and inspect. `cancel` records the worker's answer.
- The returned artifact records provider, GPU, worker digest, and remote status in its origin manifest.

## Deploying and updating the worker

These commands manage cloud state only; they never run a paid generation request. `deploy status` is read-only. `deploy update`/`build` print a plan and return `approval_required` until rerun identical with `--accept` (plus `--yes` where the example shows it). Credentials accept `env:NAME` or `private:NAME`; values are never printed. Replace each `TAG` with the actual worker image version (for example `0.1.20`) that you built and pushed.

```bash
imagen deploy secret set --name salad-api-key --key-file PATH --agent
imagen deploy status --vendor salad --name imagen-worker-3090 \
  --salad-key-ref env:SALAD_API_KEY --worker-token-ref env:IMAGEN_WORKER_TOKEN \
  --salad-org ORGANIZATION --salad-project PROJECT --agent
imagen deploy update --vendor salad --name imagen-worker-3090 --salad-gpu RTX-3090 \
  --image ghcr.io/nekoccn/imagen-worker:0.1.20 \
  --salad-key-ref env:SALAD_API_KEY --worker-token-ref env:IMAGEN_WORKER_TOKEN \
  --salad-org ORGANIZATION --salad-project PROJECT --agent
imagen deploy update --vendor salad --name imagen-qwen-3090-low --rename imagen-worker-3090 \
  --image ghcr.io/nekoccn/imagen-worker:0.1.20 \
  --salad-key-ref env:SALAD_API_KEY --worker-token-ref env:IMAGEN_WORKER_TOKEN \
  --salad-org ORGANIZATION --salad-project PROJECT --accept --yes --agent
imagen deploy update --vendor modal --modal-gpu L4 --image ghcr.io/nekoccn/imagen-worker:0.1.20 \
  --modal-token-id-ref env:MODAL_TOKEN_ID --modal-token-secret-ref env:MODAL_TOKEN_SECRET --agent
imagen deploy build --tag 0.1.20 --image ghcr.io/nekoccn/imagen-worker:0.1.20 --agent
imagen deploy build --tag 0.1.20 --image ghcr.io/nekoccn/imagen-worker-queue:0.1.20 \
  --image-target salad-queue --base-image ghcr.io/nekoccn/imagen-worker:0.1.20 \
  --salad-queue-worker-url-ref env:SALAD_QUEUE_WORKER_URL --agent
imagen deploy build --tag 0.1.20 --image ghcr.io/priv/worker:0.1.20 --push \
  --registry-user-ref env:REGISTRY_USER --registry-password-ref private:registry-password --accept --agent
imagen deploy remove --vendor salad --name imagen-worker-3090 \
  --salad-key-ref env:SALAD_API_KEY --salad-org ORGANIZATION --salad-project PROJECT --accept --yes --agent
imagen deploy remove --vendor modal --modal-token-id-ref env:MODAL_TOKEN_ID \
  --modal-token-secret-ref env:MODAL_TOKEN_SECRET --accept --yes --agent
```

- Salad `deploy update` sends a JSON merge patch (`PUT` answers 405), starts a stopped group and waits on `/readyz`. Modal app names are fixed, so `--name`/`--rename` are Salad-only.
- **Rename creates and deletes in one invocation.** Obtain separate consent for creating/starting the new group and deleting the old one before adding `--accept --yes`. Once the new group answers `/readyz`, deletion proceeds without another prompt. A failed rename can leave the new group running and billable. Check both names before taking action. Never auto-delete either.
- `deploy status` reports image, state, `/readyz`, `/healthz`, worker metadata, the matching registered remote, and drift warnings (`healthz_not_ok_readyz_ok`, `shared_volume_on_salad`, `version_drift`). Salad 503 on `/healthz` with `/readyz` 200 is a gateway/readiness symptom, not proof the worker is down. Probes send `Salad-Api-Key` when gateway auth is enabled; without it every probe is 403 and the wait can only time out.
- `deploy build` runs Docker with `--accept` separately from `deploy update`. It installs the checkout, not the PyPI release. `--image-target worker` builds the base image. `--image-target salad-queue` builds on it and needs `--salad-queue-worker-url-ref` because the vendor binary isn't redistributable. `--matting-runtime gpu` adds CUDA plus pip CUDA/cuDNN wheels. The smaller `cpu` default also serves GPU hosts.
- A push needs both registry refs. The password reaches `docker login` on stdin and is redacted from errors. Imagen rewrites pushed manifests to OCI layer media types because Modal rejects Docker's legacy mixed Docker/OCI labels with `unsupported mediatype`.
- `deploy remove` is the dedicated cloud-state deletion command (Salad `deploy update --rename` also deletes the old group once the new one answers `/readyz`; see above). Both deletion paths require `--accept` and `--yes`. Salad delete fails on a mistyped name instead of reporting success; Modal runs the verified `modal app stop` (containers end, app stays deployable). A registered remote pointing at a removed group keeps failing until re-registered (`remote add`) or removed (`remote remove NAME`).

## Local jobs

`transform`, `superres run`, and `matting run` block by default; `--wait` makes that explicit, and `--wait`/`--async` are mutually exclusive (`--async` requires a stored artifact). Deadlines scale with image size and operators (longer for model pipelines); local `--timeout` accepts finite numbers from `0` to `86400` seconds, including fractional seconds (for example `--timeout 1.5`; `0` disables the deadline), whereas `job wait`, `batch wait`, and `plan execute` require a positive integer. Same controls for agents: `--timeout`, `--budget-approval DIGEST`, `IMAGEN_POSTPROCESS_TIMEOUT`, `IMAGEN_POSTPROCESS_MEMORY_MB` (MiB, `0` removes the cap), or `config.json` `postprocess_timeout_seconds` / `postprocess_memory_mb`. Over the memory cap the run returns `approval_required` with `data.budget.digest`; rerun identical with `--budget-approval DIGEST` (interactive users answer `y`).

```bash
imagen superres run ARTIFACT_ID --model USER_SELECTED_MODEL --async --agent
imagen job get JOB_ID --agent
imagen job wait JOB_ID --timeout 900 --agent
imagen job cancel JOB_ID --scope local --agent
imagen job reconcile JOB_ID --agent
imagen session show SESSION_ID --agent
```

- Check `worker status` before `--async`. An accepted `data.job.id` means queued, not completed. `worker start` can dispatch queued paid generation. Never start it without explicit authorization for that queue.
- Human output shows a progress bar on stderr; `--output json` returns one result, `--output jsonl` streams `started`/`progress`/`terminal`. `job wait` timeout stops waiting, not processing. Local cancellation stops queued/running work and publishes no partial image.
- After a publication failure or crash, `job reconcile` recovers staged bytes without recomputing. A live executor must finish or stop first. Canceled tasks stay canceled. A crash before staging leaves nothing to recover. `worker recover` takes over expired leases for observation and recovery only. It never resends creation requests.
- TUI: `u` is the model shortcut. `t` supports both filters and local models. **Local** is the default; **Library** uses only the current session. `s` manages runtimes and weights. Downloads and per-run confirmations are separate. Agents use the CLI, not simulated TUI keys.

## Reclaim disk space

```bash
imagen cache audit --agent
imagen cache purge --plan DIGEST --yes --agent
imagen asset gc --dry-run --agent
imagen asset gc --plan DIGEST --yes --agent
```

Present the candidate list and get approval before deleting. Use the current preview's exact digest: `cache purge` takes `data.plan_digest` from `cache audit`, while `asset gc` takes `data.plan`. Exported ZIPs and artifacts referenced by undeleted sessions are unaffected. Never broaden cleanup to unrelated files.
