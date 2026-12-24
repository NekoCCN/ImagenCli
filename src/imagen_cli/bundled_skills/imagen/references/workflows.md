# Imagen workflows

Use the user's language for explanations and approval requests. Keep CLI syntax and machine identifiers unchanged.

## Configure endpoints: OpenAI-compatible first

Use the explicitly selected provider, otherwise the session provider. Ask which provider only if unresolved. Never substitute a provider. Create or update configuration only when requested. These commands store references, never literal keys:

```bash
imagen profile set local \
  --provider openai --family images \
  --base-url https://gateway.example/v1 \
  --models-path /v1/models \
  --model-default USER_SELECTED_MODEL \
  --credential-ref env:IMAGEN_API_KEY --agent
```

Only when the user chooses Gemini native:

```bash
imagen profile set gemini \
  --provider gemini --family generate_content \
  --base-url https://generativelanguage.googleapis.com/v1beta \
  --models-path /v1beta/models \
  --model-default USER_SELECTED_MODEL \
  --credential-ref env:GEMINI_API_KEY --agent
```

Custom Gemini HTTPS generation URLs must end in `/v1beta`. A gateway may use `/v1/models` for discovery and accept the `nano-banana-2` alias; let the user choose the actual model. Catalog paths replace the base URL's path on the same origin. External URLs, query strings, and fragments are rejected. New profiles default to `/v1/models`; existing profiles retain their setting when the option is omitted.

After authorization to contact the endpoint:

```bash
imagen models refresh local --agent
imagen models list local --agent
imagen models use local --id USER_SELECTED_MODEL --agent
imagen models add local --id MANUAL_MODEL_ID --agent
```

`--send-credential` is a separate, stronger disclosure: it sends the stored credential to the selected origin. Add it only with explicit approval for that disclosure (reviewed origin/path), never as part of ordinary discovery consent, and never retry with it automatically.

Gemini discovery prefers `models`; it accepts `data[].id` only when that field is absent, without additional requests. Discovery does not prove generation availability. Gemini native supports generation, image editing, and private continuation context, but not masks. Gateway compatibility is not guaranteed.

For updates, query `profile show PROFILE` first. Repeat the complete `profile set` command above with `--revision CURRENT_REVISION`, even when changing only `--models-path`. Keep the provider, family, base URL, default model and credential reference explicit. `profile update` takes `--config-file`, not individual fields. A user-authorized key-file import uses `profile secret PROFILE --key-file PATH`; never read or display the key yourself.

## Geometry and model limits

These are this build's local acceptance rules, not proof that a gateway serves the model or returns the requested dimensions. Consult installed `schema generate` / `schema edit`; the offline plan validates the selected route and model.

- This geometry table covers `openai/images` and `gemini/generate_content` (the routes below). `novelai`/`generate_image` also dispatches — follow [novelai.md](novelai.md) for it, do not apply this table. Any other profile fails with `unsupported_capability` before a plan exists. Keep the user's endpoint/model; report the limit instead of switching silently.

An explicit `request.model` wins. Otherwise, use the session's default model only when the selected profile matches the session profile. If the profile changed or the session has no model, use the selected profile's own default. On previews, verify `data.plan.model`, `target_snapshot` and `normalized_parameters`.
- OpenAI `size` accepts `auto`, `1024x1024`, `1536x1024`, and `1024x1536`. The `gpt-image-2*` family also accepts `WIDTHxHEIGHT`: both edges divisible by 16, ratio 1:3–3:1, each edge at most 3840, total pixels 655,360–8,294,400. `count` is 1–10.
- OpenAI `provider_params.quality` accepts `auto`, `low`, `medium`, `high`; `gpt-image-2.5*` also accepts `xhigh`, `max`. `input_fidelity` is edit-only. Never duplicate `count` or geometry in `provider_params`.
- Namespaced model IDs such as `A6N/gpt-image-2.5-sunburst` retain the full ID in requests; local model-family checks use its last slash-delimited segment. This does not establish gateway compatibility.
- Gemini uses top-level `aspect_ratio` and `image_size`, never `size`. Ratios: `1:1`, `1:4`, `4:1`, `1:8`, `8:1`, `2:3`, `3:2`, `3:4`, `4:3`, `4:5`, `5:4`, `9:16`, `16:9`, `21:9`. `count` must be 1.

| Gemini model | Accepted `image_size` |
|---|---|
| `gemini-3.1-flash-image` | `512`, `1K`, `2K`, `4K` |
| `gemini-3-pro-image`, `gemini-nano-banana-2.1`, gateway alias `nano-banana-2` | `1K`, `2K`, `4K` |
| `gemini-3.1-flash-lite-image` | `1K` |
| `gemini-2.5-flash-image` | Omit `image_size`; no tier control |

Use uppercase `K`; `2k` is invalid. Explain invalid requests and obtain the user's corrected choice rather than silently changing size, quality, model, or count.

Locally refused IDs: OpenAI `gpt-image-1`, `dall-e-2`, `dall-e-3`; Gemini `gemini-3-pro-image-preview`, `gemini-3.1-flash-image-preview`. A stale catalog cannot override this refusal. Do not select a replacement without the user.

For a user-selected OpenAI 2.5-family model, a 1536×864, xhigh request is:

```json
{
  "schema_version": 1,
  "operation": "generate",
  "session": "ses_REPLACE",
  "profile": "USER_SELECTED_OPENAI_PROFILE",
  "model": "A6N/gpt-image-2.5-sunburst",
  "prompt": "USER_APPROVED_PROMPT",
  "count": 1,
  "size": "1536x864",
  "provider_params": {"quality": "xhigh"}
}
```

For the user's Gemini `gemini-3.1-flash-image` request, use their Gemini profile/model, remove `size` and `provider_params.quality`, and set `"aspect_ratio": "16:9", "image_size": "2K"` at the top level. Unspecified geometry is omitted, never empty or `null`.

```bash
imagen generate --input-json request.json --dry-run --agent
```

Expect `planned` with `data.plan.normalized_parameters`. A preview saves the plan and stages files offline. Use an isolated workspace to keep those writes separate. A valid plan doesn't prove remote availability. `validation_error` and `unsupported_capability` exit with 2. Report the reason and keep the chosen route.

## Ordered edit JSON

For the [two-file edit](../SKILL.md#one-ordered-edit), resolve the user's attachments yourself. Use PNG, JPEG or WebP for OpenAI and Gemini. With flags, `generate` plus `--input` runs an edit immediately on the same route. The examples below use `--dry-run` to preview only. Choose one and check `data.plan.operation` is `edit`:

```bash
imagen generate --session poster --profile studio --model gpt-image-2 \
  --prompt 'Place the subject from image 1 on the background from image 2.' \
  --input 'first image.png' --input background.png --count 1 --dry-run --agent
```

Never add `--async` to a preview. Queueing an authorized image edit requires `edit --async` explicitly. Don't queue a request you've already executed.

Inline prompts may remain in shell history or appear in process listings. For a private or long prompt, save that text in a protected `prompt.txt` and use `--prompt-file` instead of `--prompt`:

```bash
imagen edit --session poster --profile studio --model gpt-image-2 \
  --prompt-file prompt.txt --input 'file:first image.png' --input file:background.png \
  --count 1 --dry-run --agent
```

For automation, save this as `edit.json`. JSON never infers the operation: use `edit` for primary inputs and prefix every source with `file:` or `artifact:`. Number images in the prompt starting at 1, in `inputs` order.

```json
{
  "schema_version": 1,
  "operation": "edit",
  "session": "poster",
  "profile": "studio",
  "model": "gpt-image-2",
  "prompt": "Place the subject from image 1 on the background from image 2.",
  "inputs": ["file:first image.png", "file:background.png"],
  "count": 1
}
```

```bash
imagen edit --input-json edit.json --dry-run --agent
```

To reuse a saved background, verify its ID with `session show` and `asset open`. Replace only the second token with `artifact:art_<32 hex>` using the actual ID. Don't import plain files just to mix sources. Check [route limits](../SKILL.md#one-ordered-edit) before planning. NovelAI img2img needs one primary plus explicit strength and noise. See [NovelAI references](novelai.md) for separate roles.

On `planned`, compare `data.plan.input_hashes` with the source hashes in order and `portable_context.input_artifact_ids` with the staged or selected artifacts. Review the original prompt if the snapshot is redacted. Stop here for a preview. For a direct edit instead, run `imagen edit --input-json edit.json --agent` once.

## Create and execute

Create a user-named session with `imagen session create NAME --agent`, or reuse their selected session. Put its returned ID in `request.json`:

```json
{
  "schema_version": 1,
  "operation": "generate",
  "session": "ses_REPLACE",
  "profile": "USER_SELECTED_PROFILE",
  "prompt": "USER_APPROVED_PROMPT",
  "count": 1
}
```

A direct request for one image authorizes immediate execution, even if cost is unknown. Run `imagen generate --input-json request.json --agent` once without a second confirmation. Use `--async` only for an explicit queue request.

If the user wants a separate approval step instead:

```bash
imagen generate --input-json request.json --plan-only --agent
```

For `approval_required`, read `data.plan.id` and `data.plan.plan_digest`, present the plan, and obtain authorization before execution:

```bash
imagen plan approve PLAN_ID --digest PLAN_DIGEST --agent
imagen plan execute PLAN_ID --agent
```

Check `data.artifacts` and job facts. A `null` cost is unknown, not zero. Editing uses `operation=edit`; inspect `imagen schema edit` for input fields. Do not assume a listed model supports editing.

## Recover without resubmitting

```bash
imagen job get JOB_ID --agent
imagen job reconcile JOB_ID --agent
imagen job fetch JOB_ID --agent
```

Inspect facts first. These commands do not authorize another creation request. Consider `plan retry` only for a definitely failed or canceled attempt; its new plan still needs authorization. Stop on unknown outcomes.

## Local processing and weights

For a new file from an existing still, use `imagen image export --file photo.png --to web.jpg --width 1200 --max-bytes 200000 --agent`. For an explicit library request, replace `--to web.jpg` with `--store --session SESSION_ID --format jpeg` using the existing current session ID. Never create a session implicitly. See `imagen-assets` for video and directory exports. Use `asset save` for an unchanged artifact copy.

```bash
imagen ops --agent
imagen superres models --agent
```

Postprocessing is experimental: smoothing can damage thin lines, sharpening can add noise, and upscaling can invent texture. Dependencies, licenses, and download availability come from the current catalog.

Only after the user chooses the model, reviews its source/license, and authorizes downloading:

```bash
imagen superres fetch --model realesrgan-x4plus --accept --agent
```

Never choose this example model or append `--accept` automatically. Report missing inference dependencies; do not install them without permission. Downloaded weights do not prove inference works.

For a user-selected downloaded model, prefer file-first `imagen superres run --file photo.png --model USER_SELECTED_MODEL --wait --agent` (writes a sibling file without storing unless `--store --session SES` is added), or pass `ARTIFACT_ID` for a stored artifact. Local `transform`, `superres run`, and `matting run` block by default; `--async` (stored artifacts only) returns `data.job.id` and requires a live worker. Check `worker status`; do not start a worker automatically, because it also executes queued paid requests. Obtain authorization for that queue before `worker start`.

`job get` exposes local progress and outputs. `job wait JOB_ID --timeout 900 --agent` stops waiting when its timeout expires; processing continues. A timeout on `transform`, `superres run`, or `matting run` stops computation: `--timeout` accepts finite numbers from `0` to `86400` seconds, including fractional seconds (for example `--timeout 1.5`; `0` disables the deadline), whereas `job wait`, `batch wait`, and `plan execute` require a positive integer. That deadline and the working-memory cap are agent-accessible controls (`--timeout`, `IMAGEN_POSTPROCESS_TIMEOUT`, `IMAGEN_POSTPROCESS_MEMORY_MB`), the same as for a human. Cancel a local task with `job cancel JOB_ID --scope local --agent`. `session show SESSION_ID --agent` includes all output types in `data.artifacts`, with `available` and `path`. For stages, JSONL includes progress events; JSON keeps one final result. See `imagen-assets` for local job recovery and model-workbench controls.

## Install or update these guides

```bash
imagen skills install imagen --target codex --scope project --agent
imagen skills list imagen --target codex --scope project --agent
imagen skills update imagen --target codex --scope project --agent
imagen skills uninstall imagen --target codex --scope project --agent
```

The default scope is project; `--scope global` affects other projects. `--target all` may create many agent directories: explain the scope first. Report conflicts or modified installed guides rather than adding `--force` or `--yes` without approval.

## NovelAI-compatible requests

Read [novelai.md](novelai.md) before configuring or dispatching NovelAI-compatible work.
Get separate approval for encoding, including batches; no hidden retries
or preparation. Unknown outcomes may already be charged. Preserve explicit image roles and
private-cache provenance. Offline tests do not establish live service compatibility.
