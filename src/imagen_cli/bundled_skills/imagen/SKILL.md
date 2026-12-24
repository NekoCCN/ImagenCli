---
name: imagen
version: 1.6.0
description: Use when configuring Imagen endpoints or models, generating images, editing or combining multiple images in one prompt, managing jobs, or maintaining bundled skills.
---

# Imagen CLI: generate and edit with configured providers

Imagen keeps the workspace locally. Execution sends the prompt and required images to the configured endpoint, which may charge for the request. Explain choices, approvals, errors, and results in the user's language. Preserve commands, flags, JSON keys, status values, profile/model IDs, and the user's prompt language.

**One generation or edit request runs immediately**, even with several inputs, multiple requested variations or an unknown price. Use the user's chosen provider or the session's provider. Ask which provider only if neither resolves it. Never switch providers. Don't ask again about approval, uploads for that edit or cost. Respect any explicit spending limit. Use `--dry-run` only for a preview.

| Goal | Start here |
|---|---|
| Continue an existing attempt | `plan show` for a pending plan, [inspect the job](#recover-an-existing-job) after dispatch. Don't create another request. |
| Several images guide one result | [One ordered edit](#one-ordered-edit). Use the prompt's roles, otherwise preserve attachment order. |
| Several variations of the same request | Set `count` to the number of outputs the route supports. Ask before changing the requested count or splitting requests. |
| Configure a provider or create an image | [Check the workspace and profile](#check-the-workspace-and-profile), then [prepare the request](#prepare-one-request). Repeat sequentially for a conversation. |
| Submit independent requests or check a partial batch | `imagen-batch`. Each child needs a different session. |
| Convert, compress or resize images, animations or video | `imagen-assets` covers `image export` and `video export`. Prefer `--file` and `--to`. Use the current session library only on request. |
| Browse sessions, save, export, transform, upscale, cut out, compare, make sheets, or reclaim space | `imagen-assets`. It also covers watermark directory batches and remote GPU workers on Modal or Salad. |
| Install, update, or remove agent skills | [Manage installed copies](#manage-installed-copies). No image profile needed. |

## Check the workspace and profile

For local `image batch`, model pipelines, temporal video filters, manual SynthID reports or `remote inspect`, follow `imagen-assets`. These are separate from generating a new image.
For diffusion edits of an existing file use `transform` with the `generative` step in `imagen-assets`. Confirm model license and input scope before execution. Do not silently route local edits to an API.

```bash
imagen help --agent
imagen schema generate
imagen profile list --agent
imagen session list --agent
```

Pin `--workspace DIR` if uncertain. The default is the user's workspace, not the current repository. Use the installed CLI's help and schema with full command names (`imagen schema 'plan approve'`, `imagen help 'session create'`). For machine calls use `--agent` or `--output json` with `--no-interactive`. Check both the exit code and `ok/status/data/error`.

1. Check local inventory with `imagen providers [--profile P] --agent` and `imagen models [--profile P] --agent`. Use the explicit choice first, then the session. Accept a user-supplied model ID if discovery fails, but never silently switch endpoints, providers, or models.
2. For a new profile, follow the [configuration examples](references/workflows.md). Use credential references such as `env:IMAGEN_API_KEY`. Never print credentials or inspect secret files to find a key. Reuse the intended session or create one with `session create`.
3. Only refresh a catalog with network authorization. `models refresh` contacts the endpoint; `--send-credential` needs separate permission. A listing doesn't prove generation support. Never probe alternate paths automatically.

Add `--models-path PATH` to a [complete `profile set` command](references/workflows.md) to select a same-origin catalog independently of generation. New profiles default to `/v1/models`; Google's native catalog needs `/v1beta/models`. Updates require `--revision CURRENT_REVISION` and all required profile fields. Omitting the path on update preserves it.

## One ordered edit

Use supplied images directly. Resolve attachments to accessible files or existing artifacts yourself, in prompt order (otherwise attachment order). Don't ask users to type paths, import files or convert images to IDs. If an attachment is inaccessible, ask for the image itself.

For an existing `poster` session and selected `studio` OpenAI profile, this example previews only. For a direct edit request, **omit `--dry-run` and run once**:

```bash
imagen edit --session poster --profile studio --model gpt-image-2 \
  --prompt 'Place the subject from image 1 on the background from image 2.' \
  --input 'first image.png' --input background.png \
  --count 1 --dry-run --agent
```

Inline `--prompt` text can appear in shell history and process listings. For private prompts, use `--prompt-file` with a protected file or `--prompt-stdin` from a trusted source instead. Choose one prompt source.

Repeat `--input` for each path, `file:<path>` or `artifact:art_<32 hex>`. Quote paths with spaces. `count` controls outputs. OpenAI and Gemini accept PNG, JPEG and WebP inputs.

Both `edit` and `generate` with `--input` flags run an edit immediately on the selected route. Add `--dry-run` for a preview and check `data.plan.operation`. Queue only when requested, using `edit --async`. [Prompt file and JSON alternatives](references/workflows.md#ordered-edit-json): JSON requires explicit prefixes and `"operation": "edit"` for primary inputs. A JSON `generate` with primary inputs is rejected.

| Edit route | Primary images per request |
|---|---|
| `openai/images` | 1 to 16 |
| `gemini/generate_content` | 1 to 14 on Gemini 3 series and `gemini-nano-banana-2.1`. For `gemini-2.5-flash-image`, 3 is recommended, not a hard limit. The schema ceiling of 100 isn't a provider guarantee. |
| `novelai/generate_image` | Exactly one. Keep Vibe and Precise sources in `references`, separate from `inputs`. |

If the route can't take the full list, stop and ask. Never drop, reorder, merge or split images, or change routes to fit a limit without consent.

## Prepare one request

Check the prompt, inputs, destination, model, and count against the request. Choose fields by the profile's `provider` and `family`, never by the model's display name. Other routes return `unsupported_capability`.

| Route | Top-level geometry | `count` |
|---|---|---|
| `openai` / `images` (primary) | `size`: `WIDTHxHEIGHT` or `auto`. Omit `aspect_ratio` and `image_size`. | 1 to 10 |
| `gemini` / `generate_content` (optional) | `aspect_ratio` such as `16:9`, `image_size` with uppercase `K`. Omit `size`. | 1 |
| `novelai` / `generate_image` | `size` (WIDTHxHEIGHT). Tested offline. Read [references/novelai.md](references/novelai.md) before configuration or dispatch. | 1 only |

Keep geometry and `count` at the top level and OpenAI `quality` in `provider_params`. Omit unspecified values rather than sending empty strings, `null`, or a universal `1024x1024`. Check [model limits and offline example](references/workflows.md#geometry-and-model-limits), not just the generic schema maximum.

- **Required JSON:** `schema_version` (1), `operation` (`generate` or `edit`), `session`, `prompt`. Specify `profile` and `model` if the defaults aren't the intended ones.
- **Editing:** keep primary sources in the ordered `inputs` array. Don't combine `--input-json` with request fields on the command line.
- **NovelAI only:** align each `references[]` source with one `reference_options[]` entry. Don't mix roles. Precise references require `nai-diffusion-4-5-full` or `nai-diffusion-4-5-curated`. Preserve private-cache provenance. Encoded Vibe preparation needs separate approval from generation, even for batches. Never prepare or retry silently. Offline tests don't establish live compatibility.
- **Unsupported:** omit `mask` and `retry_of_job_id` despite their presence in the generic schema. An otherwise valid masked request returns `unsupported_capability` on OpenAI/Gemini or `validation_error` on NovelAI. Planning refuses `retry_of_job_id` even with the required `ack_duplicate_cost`.

## Execute, preview or hold for review

Choose one mode. Match the JSON `operation` to the command. `--agent` selects machine output, not a preview.

- **Direct request:** run `imagen generate --input-json request.json --agent` or `imagen edit --input-json edit.json --agent` once. Check `data.job`, `data.turn` and `data.artifacts[]`. Open returned artifacts with `asset open` and report their real paths.
- **Preview only:** add `--dry-run`. Expect `planned`. The CLI saves a plan and stages files offline. Inspect `data.plan.input_hashes` and `portable_context.input_artifact_ids` in order, then `target_snapshot`, `model`, `normalized_parameters` and cost. Stop there.
- **Explicit queue:** use `--async`. Check the queue before starting a worker and obtain consent for the full queue. Independent requests require batch authorization and `batch submit --yes` via `imagen-batch`.
- **Separate approval requested:** use `--plan-only` instead of direct execution. Example:

```bash
imagen generate --input-json request.json --plan-only --agent
```

For `approval_required` (exit code 6, `ok: false`), read `data.plan.id` and `data.plan.plan_digest`. Stop if there's no valid plan.

```bash
imagen plan show PLAN_ID --agent
```

For this optional workflow, review the session, prompt, ordered inputs, target, parameters and cost. A `null` cost is unknown, not free. Replan changes and review the new digest. After approval, pass the exact digest. Execute only if `plan approve` succeeds.

```bash
imagen plan approve PLAN_ID --digest DIGEST --agent
imagen plan execute PLAN_ID --agent
```

Execution consumes this approval. Never also run the direct command for the same attempt.

## Recover an existing job

Start with `imagen job get JOB_ID --agent` in the original workspace.

| Finding | Next step |
|---|---|
| Running or `wait_timeout` | Observe with `job wait JOB_ID --timeout 600`. A wait timeout doesn't stop the job. |
| `unknown`, `outcome_unknown`, or `accepted_maybe=true` | Stop creating. The request may already have incurred charges. Inspect local facts and report uncertainty. Never regenerate or open a new session to bypass it. |
| Persisted response or staged bytes | Use `job fetch` for the response or `job reconcile` for staging. Check `session show` for publication before reporting success. |
| Definite failure with nothing recoverable | `plan retry PLAN_ID` creates a new plan. Review its parameters and obtain fresh authorization before execution. |

## Manage installed copies

Humans can use `imagen skills` or a bare subcommand to review scope, agents, and skills interactively. Agents must name a subcommand with `--agent` or `--no-interactive`. List first, then choose only the authorized action. Keep the same scope and targets throughout.

```bash
imagen skills list --target codex --scope project --agent
imagen skills install imagen --target codex --scope project --agent
imagen skills update imagen --target codex --scope project --agent
imagen skills uninstall imagen --target codex --scope project --agent
```

Repeat `--target` or use `all` for every supported agent in scope. Changes default to `project` and `universal`; `--scope global` selects the user-wide copy. Without a scope, `list` checks both. Without a target, results aggregate across agents, so `installed.project=true` doesn't identify a particular installation.

Read `data.skills[]` for `name`, bundled `version`, and `installed`/`installed_version`/`update_available` maps keyed by scope then agent with explicit targets. Verify each destination with `skills list` after changes.

| Action | Result and recovery |
|---|---|
| Install missing copies | Success returns `data.installed[]`. A `conflict` changes nothing. Inspect `data.existing[]` for `name`, `path`, `agent`, and `reason`: `exists` means managed, `unmanaged` means Imagen didn't write it, `unsafe` means a symlinked path. |
| Update changed copies | `skills update` reads the installed CLI bundle. Upgrade the CLI separately for newer content. Bare `imagen update` only checks. `data.updated[]` lists deduplicated names; `data.installed[]` has per-target paths. |
| Uninstall managed copies | Check `data.removed[]`. A clean copy needs user authorization but no CLI `--yes`. Modified copies require `--force --yes` together. The TUI always confirms first. |

**Update conflicts:** Preflight stops the whole operation on unsafe paths, unmanaged conflicts, or local edits without `--force`. Check `data.conflicts[]` and `data.current[]`. An identical unmanaged copy may count as current without becoming managed. Never take over unmanaged paths or overwrite edits without explicit consent.

**Partial updates:** `data.missing[]` and `data.installed[]` appear only after preflight. Check those lists alongside `data.failed[]` and `data.conflicts[]` when present. Install absent copies and verify each target before retrying. Neither `updated` nor `current` proves every target succeeded.
