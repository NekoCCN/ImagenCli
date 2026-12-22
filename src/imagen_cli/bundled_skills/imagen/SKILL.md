---
name: imagen
version: 1.5.6
description: Use when configuring image endpoints or models, generating or editing images, managing image tasks, or maintaining the bundled Imagen skills with the Imagen CLI.
---

# Imagen CLI: generate and edit with configured providers

Imagen keeps the workspace locally. Execution sends the prompt and required images to the configured endpoint, which may charge for the request. Explain choices, approvals, errors, and results in the user's language. Preserve commands, flags, JSON keys, status values, profile/model IDs, and the user's prompt language.

| Goal | Start here |
|---|---|
| Continue an existing attempt | `plan show` for a pending plan, [inspect the job](#recover-an-existing-job) after dispatch. Don't create another request. |
| Configure a provider or plan one generation or edit | [Check the workspace and profile](#check-the-workspace-and-profile), then [prepare the request](#prepare-one-request). Repeat sequentially for a conversation. |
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

1. Check local inventory with `imagen providers [--profile P] --agent` and `imagen models [--profile P] --agent`. Ask about missing or ambiguous choices. Accept a user-supplied model ID if discovery fails, but never silently switch endpoints, providers, or models.
2. For a new profile, follow the [configuration examples](references/workflows.md). Use credential references such as `env:IMAGEN_API_KEY`. Never print credentials or inspect secret files to find a key. Reuse the intended session or create one with `session create`.
3. Only refresh a catalog with network authorization. `models refresh` contacts the endpoint; `--send-credential` needs separate permission. A listing doesn't prove generation support. Never probe alternate paths automatically.

Add `--models-path PATH` to a [complete `profile set` command](references/workflows.md) to select a same-origin catalog independently of generation. New profiles default to `/v1/models`; Google's native catalog needs `/v1beta/models`. Updates require `--revision CURRENT_REVISION` and all required profile fields. Omitting the path on update preserves it.

## Prepare one request

Confirm the prompt, inputs, destination, model, and count. Choose fields by the profile's `provider` and `family`, never by the model's display name. Other routes return `unsupported_capability` before approval.

| Route | Top-level geometry | `count` |
|---|---|---|
| `openai` / `images` (primary) | `size`: `WIDTHxHEIGHT` or `auto`. Omit `aspect_ratio` and `image_size`. | 1 to 10 |
| `gemini` / `generate_content` (optional) | `aspect_ratio` such as `16:9`, `image_size` with uppercase `K`. Omit `size`. | 1 |
| `novelai` / `generate_image` | `size` (WIDTHxHEIGHT). Tested offline. Read [references/novelai.md](references/novelai.md) before configuration or dispatch. | 1 only |

Keep geometry and `count` at the top level and OpenAI `quality` in `provider_params`. Omit unspecified values rather than sending empty strings, `null`, or a universal `1024x1024`. Check [model limits and offline example](references/workflows.md#geometry-and-model-limits), not just the generic schema maximum.

- **Required JSON:** `schema_version` (1), `operation` (`generate` or `edit`), `session`, `prompt`. Specify `profile` and `model` if the defaults aren't the intended ones.
- **Editing:** use `edit` with primary `inputs`. Each source is `file:<path>` or `artifact:art_<32 hex>`. Missing edit inputs fail structural validation on every route.
- **NovelAI only:** align each `references[]` source with one `reference_options[]` entry. Don't mix roles. Precise references require `nai-diffusion-4-5-full` or `nai-diffusion-4-5-curated`. Preserve private-cache provenance. Encoded Vibe preparation needs separate approval from generation, even for batches. Never prepare or retry silently. Offline tests don't establish live compatibility.
- **Unsupported:** omit `mask` and `retry_of_job_id` despite their presence in the generic schema. An otherwise valid masked request returns `unsupported_capability` on OpenAI/Gemini or `validation_error` on NovelAI. Planning refuses `retry_of_job_id` even with the required `ack_duplicate_cost`.

## Review before execution

Choose one command. Each `request.json` must match its command's `operation`; use separate files for generation and editing.

```bash
imagen generate --input-json request.json --agent
imagen edit --input-json request.json --agent
imagen generate --input-json child.json --dry-run --agent
```

These calls freeze a plan offline. Even `--dry-run` (`planned`) writes the plan and stages `file:` inputs. A normal pending plan returns `approval_required` (exit code 6, `ok: false`). Read `data.plan.id` (`pln_<32 hex>`) and `data.plan.plan_digest`. Stop if there's no valid plan.

```bash
imagen plan show PLAN_ID --agent
```

Show the scope, destination, and cost information. A `null` cost is unknown, not free. **Only after explicit authorization for this request**, pass the exact digest as a flag. Execute only if approval succeeds.

```bash
imagen plan approve PLAN_ID --digest DIGEST --agent
imagen plan execute PLAN_ID --agent
```

Execution consumes approval. Check `data.job`, `data.turn`, and `data.artifacts[]`. Use `asset open` on the returned IDs to verify the images and report their real paths.

`--async` queues work and CLI `batch submit` approves and executes directly. Neither is a preview. Obtain authorization for the full scope before using either. Check the queue before starting a worker because it can dispatch other paid requests.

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
