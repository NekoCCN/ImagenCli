---
name: imagen-assets
version: 1.15.1
description: Use when browsing or resuming Imagen sessions, importing or saving artifacts, applying local transforms, comparing images, upscaling, removing watermarks from images or video in single runs or directory batches, using a remote GPU endpoint, or reclaiming workspace disk space.
---

# Imagen sessions, local image work, and remote GPU workers

Explain choices, confirmations, and results in the user's language. Keep commands, flags, IDs, and JSON keys unchanged. Check installed `imagen help`/`schema` before using an unfamiliar command.

## Ground rules (apply everywhere)

- Prefer keeping work on plain files. `transform`, `superres run`, `matting run`, and `sheet` take `--file` (sheet: `--files` repeated) and write a new file; `compare` also takes files but is metric-only and writes nothing. File mode stores nothing unless `--store --session SES` is added. Default output is the sibling `<stem>.imagen<ext>`; `--to PATH` overrides. It never overwrites the source or an existing file.
- Store a result in the database only when the user asks: add `--store --session SES` (session name or id), or import explicitly with `session import-image`. Stored sources still produce new artifacts; nothing overwrites an input. Use the user's exact session/artifact, never a similar-looking one.
- Before any paid dispatch, download, dependency install, deletion, or forced overwrite: get explicit authorization for that specific action, show the destination and cost facts available, and treat `null` cost as unknown, not free. Never print credentials or read secret files to find a key.
- Output must be seen to count: open the actual result file/artifact and report its real path. Success of the command alone is not visual verification.
- `unknown`, `outcome_unknown`, or `accepted_maybe=true` means stop creating and inspect the recorded job (`job get`, `job reconcile`, `batch get`, `remote job get`). Never resubmit, regenerate, or open a new session to bypass uncertainty.

## Sessions and artifacts

```bash
imagen session list --agent
imagen session show ses_... --agent
imagen session resume ses_... --agent
imagen session fork ses_... --from-turn trn_... --name branch --agent
imagen session export ses_... --to backup.zip --agent
imagen session import backup.zip --agent
imagen session import-image ses_... photo.png --agent
imagen asset show art_... --agent
imagen asset open art_... --agent
imagen asset save art_... ./copy.png --agent
```

- `session show` returns `data.artifacts` (generated, transformed, model, and sheet outputs). Check each `available` and `path`; unavailable files keep their records. Import remaps IDs and resolves duplicate names. Exports omit credentials and private storage.
- Deletion is explicit and needs user approval first: `session delete SES --yes` logically deletes a session and frees its name; `session remove-artifact SES ART` / `session remove-image SES ART` unlink one artifact from a session (add `--purge` only when the user explicitly wants the bytes gone too); `asset delete ART` / `asset remove ART` permanently removes a stored artifact record. Never delete to "clean up" without the user naming the exact session/artifact.
- `session import-image` copies an external file in as a new artifact without changing the source. Prefer `--file` mode for one-off work.
- `asset save` writes a verified copy to a new path and refuses existing files; pick another name.

## Deterministic local post-processing (file-first)

```bash
imagen ops --agent
imagen ops --op pixelate --agent
imagen transform --file photo.png --op pixelate:scale=4 --agent
imagen transform --file photo.png --op invert --timeout 1.5 --agent
imagen transform --file photo.png --preset RECIPES_KEY --to out.png --agent
imagen transform art_... --pipeline pipeline.json --agent
imagen compare --file a.png --second-file b.png --agent
imagen compare --first art_a --second art_b --agent
imagen sheet --files a.png --files b.png --to sheet.png --agent
imagen sheet --artifacts art_a,art_b,art_c --columns 3 --agent
```

- `transform` needs exactly one of `--op`, `--pipeline`, `--preset`, and exactly one source (artifact id or `--file`). Look up operator/preset keys with `imagen ops`; never guess names or parameters. `--op` is one operator with inline parameters (`pixelate:scale=4`).
- Artifact inputs create a new artifact; `--file` inputs write a new file and store nothing unless `--store --session SES` is added. File mode always runs in the foreground — `--async` with `--file` is refused (`--async` needs a stored job); `--store` does not change that.
- `compare` is **metric-only**: it writes no output file (needs the postprocess extra and equal dimensions; the result carries `psnr`/`ssim`/`identical` plus dimensions). Do not try to open a compare "output".
- `sheet` output geometry comes from `--columns`/`--cell` (and gap), not from the first input; the first input only supplies the default output path. From artifacts, the destination session is inferred only when all inputs share **exactly one** live session (zero or several shared sessions both fail) — otherwise pass `--session SESSION_ID` with the real id (a session name does not resolve here).
- Post-processing is experimental: do not claim better perceptual quality from metric changes.

## Super-resolution and restoration

`superres run` upscales; catalog peers `film-degrainer` and `dejpg-srformer-light` restore at the same size instead. Read the catalog task/source/license; do not infer capability from the command name.

```bash
imagen superres models --agent
imagen superres doctor --backend cuda --agent
imagen superres install --backend cpu --agent
imagen superres fetch --model realesrgan-x4plus --accept --agent
imagen superres run --file photo.png --model USER_SELECTED_MODEL --backend cpu --tile 256 --overlap 16 --timeout 900 --wait --agent
```

- Installs are two approvals: preview first (no `--accept`), then add `--accept` only after authorization. Backends: `cpu`, `cuda`, `openvino`. Install targets the current venv, refuses system Python and conflicting ONNX packages, and never installs drivers. Restart Imagen afterwards. Installing dependencies does not authorize weight downloads or paid calls.
- `--accept` on `fetch`/`run` authorizes downloading missing weights; already-downloaded weights need no flag. Legacy `transform --op 'superres:model=NAME,...'` still works. Report permission/dependency errors; never pass off resizing as model upscaling.
- `superres doctor` runs one tile on a 32×32 sample. The command exits `succeeded` whenever a runtime provider exists, even with no weights downloaded (`data.inference: false`, `data.status: ready`) — that is **not** proof your model runs. Require `data.inference: true` (and read `data.provider_used`/`data.model`) before trusting a `--backend` choice for a specific model; it proves the backend, not output quality. Same rule for `matting doctor`.

## Matting (local alpha cutouts)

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
imagen matting run ARTIFACT_ID --agent
imagen matting run ARTIFACT_ID --remote worker --agent
imagen transform --file photo.png --op 'matte:model=birefnet-lite' --agent
```

- Local runs need the `ai-onnx` runtime and weights: preview/explicitly authorize with `matting install --model NAME --accept` (runtime + weights) or `matting fetch NAME --accept` (weights only). `matting doctor` only *proves* a backend when it reports `data.inference: true` for the chosen `--model`/`--backend` — an outer `succeeded` with `inference: false` means runtime present but no usable weights/model selected. Hosted (api) `doctor` is an availability check only.
- Hosted models: first run without `--accept-api` to get `data.api_digest` plus the `data.api` upload/cost disclosure (destination `api.replicate.com`, charges apply); show it, ask, then repeat the identical command with `--accept-api DIGEST`. Token comes from `REPLICATE_API_TOKEN`; never print it. Do not mix API models with `--remote` or an explicit local `--backend`. File results stay files unless `--store --session` is given.
- The shipped default is `birefnet-lite` (MIT, BiRefNet_lite export, 1024×1024): soft edges on hair/fur for photos and illustration. Non-commercial weights are deliberately absent from the catalog; never present them as drop-in defaults. `--tile 0` = model-sized default tiling (large images still run multiple tiles — it is not a guaranteed one-pass), `--overlap` hides seams, `--feather`/`--edge-shift` soften/tighten the edge — leave at 0 unless asked. Negative values such as `--edge-shift=-0.1` work in `=` form on every shell; the space form (`--edge-shift -0.1`) is also accepted by current builds.
- Remote matting follows the same digest flow as remote watermark work below (first submission returns `approval_required` with `data.job_digest`; rerun identical with `--accept-remote DIGEST`). The worker image must report `capabilities.matte` true in `/v1/meta`; otherwise rebuild with `IMAGEN_MATTING=1` / `deploy build --matting-runtime gpu`.
- GPU is not automatically faster: small images on small cards can lose to CPU. Measure with `matting doctor` (require `data.inference: true`) before claiming a speedup. If VRAM is tight, BiRefNet-lite can fail as a backend memory error — or fall back to fp16 (`--precision fp16`) — rather than a crash; treat any fixed GB threshold as a heuristic, not a guarantee.
- Never guarantee a matte: thin strands, glass, and translucency can be judged wrong and leave background colour on the edge.

## Watermark inspection and removal

Watermark work reads a published artifact and writes a new artifact (or, for directory batches, new plain files). All local watermark commands — including read-only `identify`/`classify`/`metadata` — need the isolated raiw environment: check `watermark status` first (`data.ready`), and if the interpreter is missing, an `identify` failure means "environment not installed", never "no watermark found". Start read-only and report what checks actually found; never assume a mark exists.

```bash
imagen watermark status --agent
imagen watermark identify ARTIFACT_ID --agent
imagen watermark metadata ARTIFACT_ID --agent
imagen watermark metadata ARTIFACT_ID --remove --agent
imagen watermark classify ARTIFACT_ID --agent
imagen watermark classify ARTIFACT_ID --source --agent
imagen watermark visible ARTIFACT_ID --remote worker --agent
imagen watermark visible ARTIFACT_ID --backend lama --mark NAME --agent
imagen watermark erase ARTIFACT_ID --region 1640,1930,400,100 --agent
imagen watermark invisible ARTIFACT_ID --pipeline sdxl-zimage --agent
imagen watermark all ARTIFACT_ID --pipeline sdxl-zimage --agent
imagen watermark resample ARTIFACT_ID --agent
imagen watermark resample ARTIFACT_ID --model realesrgan-x4plus --factor 0.25 --backend cuda --tile 512 --overlap 32 --agent
```

- `identify`, `metadata` (without `--remove`), and `classify` publish nothing. `classify` judges pixels by default; `--source` judges the likely source pipeline. Neither is provenance; neither detects SynthID.
- `metadata --remove` strips AI metadata (C2PA, EXIF, XMP, IPTC, PNG text) into a copy — that is not pixel-level removal.
- `visible` removes registered marks on CPU backends (`cv2`, `migan`, `lama`); `--mark NAME` targets one mark; `--sensitivity strict` keeps the high-precision gate. It also accepts `--remote worker` with the same digest flow as other remote watermark work. `erase` inpaints the `--region` boxes for marks the registry does not cover; each region is repeatable (`--region x,y,width,height`, boxes must lie inside the image), backends are `cv2`/`migan`/`lama`, and `--inpaint-method telea|ns` plus `--dilate N` tune the fill.
- `invisible` regenerates pixels through an image model to disrupt invisible marks such as SynthID-class marks. There is no local SynthID pixel detector, so never claim a hidden mark is verified gone. Regeneration changes detail and lowers fidelity; never call it lossless or an improvement.
- `all` runs visible → invisible → metadata in order, skipping the invisible stage when there is no signal or no GPU.
- `resample` downsamples (by `--factor`, default `1/scale` of the chosen `--model`) and reconstructs with a super-resolution model; `--backend`, `--tile`, `--overlap` choose the execution. Local-only, no `--remote`, no raiw environment, always reports `verified: false`. The intermediate size is rounded, so odd dimensions can shift slightly (e.g. 7×9 → 8×8 with the default) — read the measured geometry from the result report instead of assuming the input size; a smaller factor shrinks the output on purpose. Fetch weights explicitly first; never substitute resizing.

GPU pipelines (`invisible`, `all`) need the isolated `remove-ai-watermarks` environment: `watermark status` reports readiness/version/capabilities/memory cap; `watermark setup` previews, `--accept` creates it. Choose extras by need — `--extras visible`; `visible,qwen-zimage` for `invisible`/`all`; `visible,classify,source-classify` for classification; `visible,video,diffusion` for video. `watermark update --accept` builds and probes a new environment before switching. Each pipeline has its own license: state it, then pass `--accept-license` only after the user confirms that pipeline. Default pipeline `sdxl-zimage` is the smallest stack; the shared Z-Image face stage loads only when a face is detected. Over the memory cap, the run returns `approval_required` with `data.budget.digest` — rerun identical with `--budget-approval DIGEST`. Use `--tile`, `--tile-size`, `--tile-overlap`, `--cpu-offload`, `--force`, `--strength`, `--seed`, `--humanize`, `--unsharp`, `--controlnet-conditioning-scale`, `--adaptive-polish`, `--text-manifest`, `--fidelity-anchor`, `--max-resolution`, `--max-seconds` only when the task needs them.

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
- `video visible` needs a mark repeating at a stable position across adjacent frames; a miss publishes nothing — do not claim cleanup.
- `video all` always writes an output and may add lossy VAE regeneration with `--include-invisible`. `video invisible` shares one noise field across frames and changes resolution/frame rate/detail; it cannot certify SynthID removal, and the audio watermark stays unverified.

## Directory batches

```bash
imagen watermark batch ./images --mode visible --to ./images_clean --agent
imagen watermark batch ./images --mode all --accept-license --to ./images_clean --agent
imagen watermark video batch ./videos --mode all --to ./videos_clean --agent
```

Image modes: `visible`, `metadata`, `all`, `invisible`. Video modes: `all`, `visible`, `metadata`. Output directory must be outside the source and empty; existing files are never replaced. Batches write plain files: no session/artifact records and no budget digest per run; image `all`/`invisible` still need `--accept-license`. Report counts and every error in `data.report.errors`; a per-file failure does not stop the batch.

## Remote GPU endpoints (Modal / Salad workers)

Register an endpoint only with user authorization and a credential reference (`env:NAME`); never read, print, or embed the credential. Name registrations `worker` (or record the name you used) — later `--remote worker` examples assume that name; a registration named `modal`/`salad` must be referenced by that name instead. The worker ships in the repo but not in the wheel — deploy from a clone following `deploy/README.md` (Modal) and `deploy/salad/README.md` (Salad queue mode). Salad Container Gateway also needs `--gateway-credential-ref env:SALAD_API_KEY`; the worker bearer stays in `--credential-ref`.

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
- Remote gates resolve in order, retaining every flag you already added: for `invisible`/`all`, a missing `--accept-license` returns `approval_required` with `data.license` **before** any remote digest exists — confirm the license first; with a memory cap configured (`--memory-mb` or settings), the next step can return `approval_required` with `data.budget.digest` — rerun identical with `--budget-approval DIGEST`; only then does the submission return `data.job_digest`. Show the digest and destination, ask for authorization, then rerun the identical command adding `--accept-remote DIGEST`. Matting remote has no license or budget gate on the remote path (local matting budgets apply locally only) and goes straight to `data.job_digest`.

```bash
imagen watermark invisible ARTIFACT_ID --remote worker --pipeline sdxl-zimage --accept-license --agent
imagen remote job resume rmt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --agent
imagen remote job retry-interrupted rmt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --agent
imagen remote job cancel rmt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --agent
```

- `resume` re-reads a queued/running/succeeded job and fetches its output (observation only); `retry-interrupted` **re-uploads the original bytes** under the same digest for an interrupted job — a new submission, not a status query, so confirm before using it; `cancel` records the worker's answer. For an `unknown` job with no remote provider identity, stop and inspect rather than repeating the submission. A sync endpoint must answer inline within its short limit; a queue/shared-volume endpoint is polled up to `--max-seconds`.
- The returned artifact records provider, GPU, worker digest, and remote status in its origin manifest.
- Publishing an image or creating cloud resources is outward-facing: only after explicit authorization.

## Deploying and updating the worker

These commands manage cloud state only; they never run a paid generation request. `deploy status` is read-only. `deploy update`/`build` print a plan and return `approval_required` until rerun identical with `--accept` (plus `--yes` where the example shows it). Credentials accept `env:NAME` or `private:NAME`; values are never printed. Replace each `TAG` with the actual worker image version (for example `0.1.20`) that you built and pushed.

```bash
imagen deploy secret set --name salad-api-key --key-file PATH --agent
imagen deploy status --vendor salad --name imagen-worker-3090 \
  --salad-key-ref env:SALAD_API_KEY --worker-token-ref env:IMAGEN_WORKER_TOKEN \
  --salad-org ORGANIZATION --salad-project PROJECT --agent
imagen deploy update --vendor salad --name imagen-worker-3090 \
  --image ghcr.io/nekoccn/imagen-worker:0.1.20 \
  --salad-key-ref env:SALAD_API_KEY --worker-token-ref env:IMAGEN_WORKER_TOKEN \
  --salad-org ORGANIZATION --salad-project PROJECT --agent
imagen deploy update --vendor salad --name imagen-qwen-3090-low --rename imagen-worker-3090 \
  --image ghcr.io/nekoccn/imagen-worker:0.1.20 \
  --salad-key-ref env:SALAD_API_KEY --worker-token-ref env:IMAGEN_WORKER_TOKEN \
  --salad-org ORGANIZATION --salad-project PROJECT --accept --yes --agent
imagen deploy update --vendor modal --image ghcr.io/nekoccn/imagen-worker:0.1.20 \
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

- Salad `deploy update` sends a JSON merge patch (a `PUT` answers 405), starts a stopped group before waiting, and waits on `/readyz`. Renaming is create-then-delete **within one invocation, and both `--accept` and `--yes` must be present before it starts** (there is no second step where you approve the delete after readiness): get separate consent for the create/start and for deleting the old group before adding the flags; the old group is deleted once the new one answers `/readyz`. A failure mid-rename leaves the new group running (billable) — check both names afterwards, do not rerun blindly or auto-delete either. Modal app names are fixed, so `--name`/`--rename` are Salad-only.
- `deploy status` reports image, state, `/readyz`, `/healthz`, worker metadata, the matching registered remote, and drift warnings (`healthz_not_ok_readyz_ok`, `shared_volume_on_salad`, `version_drift`). Salad 503 on `/healthz` with `/readyz` 200 is a gateway/readiness symptom, not proof the worker is down. Probes send `Salad-Api-Key` when gateway auth is enabled; without it every probe is 403 and the wait can only time out.
- `deploy build` runs Docker from a repository checkout and requires `--accept`; it is never part of `deploy update`, and it installs the checkout, not the PyPI release. `--image-target worker` builds the base image; `--image-target salad-queue` builds the queue image on top and needs `--salad-queue-worker-url-ref` because the vendor binary is not redistributable. `--matting-runtime gpu` adds CUDA plus pip CUDA/cuDNN wheels; the default `cpu` keeps the image small and still serves a GPU host. A push needs both registry refs; the password reaches `docker login` on stdin and is redacted from errors. Pushed images get their manifest rewritten to the OCI layer media type — Docker's legacy builder mixes Docker/OCI labels and Modal refuses that mixture with `unsupported mediatype`, so a successful push can still fail to deploy without the rewrite.
- `deploy remove` is the dedicated cloud-state deletion command (Salad `deploy update --rename` also deletes the old group once the new one answers `/readyz`; see above). Both deletion paths require `--accept` and `--yes`. Salad delete fails on a mistyped name instead of reporting success; Modal runs the verified `modal app stop` (containers end, app stays deployable). A registered remote pointing at a removed group keeps failing until re-registered (`remote add`) or removed (`remote remove NAME`).

## Local jobs: progress, cancellation, recovery

`transform`, `superres run`, and `matting run` block by default; `--wait` makes that explicit, and `--wait`/`--async` are mutually exclusive (`--async` requires a stored artifact). Deadlines scale with image size and operators (longer for model pipelines); local `--timeout` accepts finite numbers from `0` to `86400` seconds, including fractional seconds (for example `--timeout 1.5`; `0` disables the deadline), whereas `job wait`, `batch wait`, and `plan execute` require a positive integer. Same controls for agents: `--timeout`, `--budget-approval DIGEST`, `IMAGEN_POSTPROCESS_TIMEOUT`, `IMAGEN_POSTPROCESS_MEMORY_MB` (MiB, `0` removes the cap), or `config.json` `postprocess_timeout_seconds` / `postprocess_memory_mb`. Over the memory cap the run returns `approval_required` with `data.budget.digest`; rerun identical with `--budget-approval DIGEST` (interactive users answer `y`).

```bash
imagen superres run ARTIFACT_ID --model USER_SELECTED_MODEL --async --agent
imagen job get JOB_ID --agent
imagen job wait JOB_ID --timeout 900 --agent
imagen job cancel JOB_ID --scope local --agent
imagen job reconcile JOB_ID --agent
imagen session show SESSION_ID --agent
```

- `--async` needs a running worker (check `worker status` first); the accepted result's `data.job.id` is a queued job, not completed inference. `worker start` also dispatches queued paid generation, so it needs explicit authorization for that queue — never start a worker just to make a local command work.
- Human output shows a progress bar on stderr; `--output json` returns one result, `--output jsonl` streams `started`/`progress`/`terminal`. `job wait` timeout stops waiting, not processing. Local cancellation stops queued/running work and publishes no partial image.
- After a publication failure or crashed executor, `job reconcile` recovers already-staged bytes; it never recomputes. A live executor must finish or stop first. Canceled tasks stay canceled; a crash before staging has nothing to recover. If a worker died holding leases, `worker recover` takes over the expired leases for observation/recovery only — it never re-sends creation requests.
- TUI: `u` opens the model workbench for the active artifact, or opens a file picker for an external file when no image is open (even in an empty workspace); **More → Process external file** is also available anytime. External-file runs default to **File only** (sibling file, not stored), with **File + store** opt-in when a session is active, and run synchronously via `superres run --file` (same license/budget confirmations; no mid-run cancel). `s` manages runtimes/weights; downloads and per-run license confirmations are separate actions, and closing the page during a download does not cancel it. Agents use the CLI, not simulated TUI keys.

## Reclaim disk space

```bash
imagen cache audit --agent
imagen cache purge --plan DIGEST --yes --agent
imagen asset gc --dry-run --agent
imagen asset gc --plan DIGEST --yes --agent
```

Present the candidate list and get approval before deleting. Use the digest from the current dry run; never invent one — note the field differs: `cache purge` takes `data.plan_digest` from `cache audit`, while `asset gc` takes `data.plan`. Exported ZIPs are unaffected; artifacts referenced by undeleted sessions are not collected. Never broaden cleanup to unrelated files.
