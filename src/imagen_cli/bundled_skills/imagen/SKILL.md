---
name: imagen
version: 1.5.1
description: Use when configuring image endpoints or models, generating or editing images, managing image tasks, or maintaining the bundled Imagen skills with the Imagen CLI.
---

# Imagen CLI: generate and edit with configured providers

Use Imagen's CLI with configured image providers and a persistent local workspace. Local storage does not mean generation runs locally. Explain choices, approvals, errors, and results in the user's language; keep commands, flags, JSON keys, status values, profile/model IDs, and the user's prompt language unchanged.

## Discover before acting

```bash
imagen help --agent
imagen schema generate
imagen profile list --agent
```

Use the installed version's help and schema; never guess flags. For machine calls use `--agent` or `--output json` plus `--no-interactive`, and check exit code plus `ok/status/data/error`. Pin `--workspace DIR` whenever the workspace is not certain — without it the CLI uses the default user workspace, not the current repository. Use full command names with `help`/`schema` (for example `imagen schema 'plan approve'`, `imagen help 'session create'`); `schema`/`help` accept only `--workspace`, `--output`, `--no-interactive`. Ask the user when profiles or models are missing or ambiguous. Never print credentials or inspect secret files to find a key.

## Generate and edit (approval flow)

1. Confirm prompt, inputs, profile, model, and count. Say where inputs will be sent.
2. Create or reuse the session (`session create` / `session list`). `generate`/`edit` freezes a plan from a JSON file; it sends no creation request. Required fields: `schema_version` (1), `operation` (`generate` or `edit`; use `edit` when `inputs` is set), `session`, `prompt`. Optional: `profile`, `model`, `inputs`, `count`, `size`, `aspect_ratio`, `image_size`, `provider_params`, `references`, `reference_options`. Reference inputs are strings: `file:<path>` for a local file or `artifact:art_<32 hex>` for a stored artifact. `mask` and `retry_of_job_id` exist in the generic schema but the planning entrypoint refuses them — do not send them; masked editing is not available through this CLI. The refusal differs by route **when the rest of the request is otherwise valid** (an `edit` without primary `inputs` fails structural validation first, on every route): OpenAI/Gemini with a mask returns `unsupported_capability`, while NovelAI returns `validation_error` ("NovelAI does not support masks or native context"); `retry_of_job_id` likewise is not an executable planning path (it needs the paired `ack_duplicate_cost` and is refused at planning). References are NovelAI-only: each `references[]` entry needs one aligned `reference_options[]` entry, precise references are limited to `nai-diffusion-4-5-full`/`nai-diffusion-4-5-curated`, and mixed roles are rejected — for OpenAI/Gemini edits use `inputs` instead. `generate` and `edit` need separate JSON files with the matching `operation`; one file cannot serve both.

```bash
imagen generate --input-json request.json --agent
imagen edit --input-json request.json --agent
imagen generate --input-json child.json --dry-run --agent
```

`--dry-run` is offline (it sends no creation request) but it is **not read-only**: it still freezes the plan and stages any `file:` inputs into the workspace. A normal call returns `approval_required` (exit code 6, `ok: false`) carrying `data.plan.id` (`pln_<32 hex>`) and `data.plan.plan_digest` — scripts that only accept exit 0 will miss a pending plan. With no valid plan or no user authorization, stop.

3. Present the plan's scope, destination, and any cost information. `approval_required` is pending approval — not failure, not success. A `null` cost is unknown, not free.
4. Only after explicit authorization for this request, approve then execute. `plan approve` takes the plan id as its only positional argument; the digest is a flag, repeated verbatim:

```bash
imagen plan approve PLAN_ID --digest DIGEST --agent
imagen plan execute PLAN_ID --agent
imagen plan show PLAN_ID --agent
```

5. Read real artifact IDs/paths from the result and open the output (`asset open`) to verify it.

`--async` and `batch submit` queue or execute paid requests; they need authorization for that scope, not just permission to plan. In the TUI command palette, `batch submit` opens a dispatch confirmation dialog (defaulting to No) before running; CLI `batch submit` approves and executes directly.

Geometry comes from the selected profile's `provider`/`family`, never the model's display name:

| Route | Top-level fields | Count per request |
|---|---|---|
| `openai` / `images` | `size`: pixels (`WIDTHxHEIGHT`) or `auto` | 1–10 |
| `gemini` / `generate_content` | `aspect_ratio` (e.g. `16:9`); `image_size` (model tier, uppercase `K`) | 1 |

`openai`/`images` and `gemini`/`generate_content` are the two routes this table covers; `novelai`/`generate_image` also dispatches but follows [references/novelai.md](references/novelai.md) instead of this geometry table. Any other route is refused with `unsupported_capability` before approval. OpenAI rejects `aspect_ratio`/`image_size`; Gemini rejects `size`. Omit unspecified fields — no empty strings, `null`, or universal `1024x1024`. Keep `count`/geometry at top level; OpenAI options such as `quality` go in `provider_params`. The generic schema count maximum is not the route limit. Model-specific limits and an offline example: [workflows](references/workflows.md#geometry-and-model-limits).

For `unknown`, `outcome_unknown`, or `accepted_maybe=true`: stop creating, inspect `job get`/`job reconcile` facts, and never regenerate or open a new session to bypass uncertainty.

## Providers and models

- OpenAI-compatible Images (`openai`/`images`) is the primary setup; Gemini native (`gemini`/`generate_content`) is optional. A model name or catalog schema does not select the protocol.
- Prefer the user's selected profile and catalog model. If discovery fails, accept a user-supplied ID; never silently switch provider, endpoint, or model.
- `profile set PROFILE --models-path PATH` configures an independent same-origin catalog path. New profiles default to `/v1/models`; Google's native catalog needs `/v1beta/models`. Omitting it on update preserves the setting.
- Offline inventory first: `imagen providers [--profile P] --agent` and `imagen models [--profile P] --agent` read local configuration and never touch the network. `models refresh` contacts the endpoint and needs network authorization. `--send-credential` additionally discloses the configured credential and needs its own approval. A catalog entry is not capability or availability evidence; do not probe alternate paths automatically.
- Agents use the CLI. The TUI uses selectors with text fallbacks; both share validation and execution.

Configuration examples: [workflows](references/workflows.md). NovelAI-compatible work: read [novelai](references/novelai.md) first.

## Maintaining these skills

Humans run `imagen skills` (or a bare subcommand) for interactive scope/agent/skill selection with review and explicit override confirmation. Agents and scripts must name a subcommand and pass `--agent` or `--no-interactive` with explicit scope and targets; do not drive the human wizard.

```bash
imagen skills install imagen --target codex --scope project --agent
imagen skills list --target codex --scope project --agent
imagen skills update imagen --target codex --scope project --agent
imagen skills uninstall imagen --target codex --scope project --agent
```

`--target` is repeatable; use `all` for every agent supporting the scope. Defaults differ by subcommand: mutating commands default to `scope=project` and `target=universal`; `list` without `--scope` reports both `project` and `global`, and without `--target` it aggregates across every supported agent (so `installed.project=true` does not prove a specific agent has the skill). `list` data is `data.skills[]` with `name`, `version` (bundled), and maps `installed`/`installed_version`/`update_available` keyed `scope -> agent` when `--target` is given (aggregate booleans/versions when it is not). `install` returns `conflict` with `data.existing[]` (`name`/`path`/`agent`/`reason`: `exists` = a managed copy is present, `unmanaged` = a directory Imagen did not write, `unsafe` = symlinked path) and changes nothing; `--force` overwrites only managed copies and never takes over unmanaged directories.

Keep the same explicit target and scope throughout; `--scope global` is the user-wide copy. `skills update` reads bundled content from the installed CLI — upgrade the CLI separately for newer skills (top-level `imagen update` only checks whether a newer CLI exists; it installs nothing). A missing copy needs `install`, not `update`. Inspect conflicts before considering `--force`; never overwrite local edits without authorization. Unmanaged directories are never taken over.

## Related skills

- `imagen-assets`: sessions, artifacts, transforms, exports, upscaling, watermarks (image/video, single or directory batch), remote GPU workers (Modal/Salad deploy assets), disk reclamation. Post-processing is experimental and file-first (`--file` writes a new file without storing unless `--store --session` is added; stored sources write a new artifact); never overwrite originals. Weight downloads, dependency installs, deletion, and forced overwrites need explicit approval. Local processing controls match between agents and users (`--timeout`, including fractional seconds and `0`, `IMAGEN_POSTPROCESS_TIMEOUT`, `IMAGEN_POSTPROCESS_MEMORY_MB`).
- `imagen-batch`: multiple paid provider requests with per-child parameters and partial-failure handling.
- Updating an installed copy: `skills update` reinstalls only managed copies whose bundled content changed. It has two phases: **preflight** conflicts (unmanaged/unsafe paths, drifted copies without `--force`) abort the whole batch — the result carries `data.conflicts[]`/`data.current[]` and no `data.missing[]`/`data.installed[]` keys; **application** failures after preflight can be partial — inspect whichever of `data.installed[]`/`data.missing[]`/`data.failed[]`/`data.conflicts[]` are present and verify per target with `skills list` before retrying (an identical unmanaged copy counts as `current`, not as a new managed copy). Absent copies report in `data.missing[]` (use `install`). `skills uninstall` removes only managed copies: a clean managed copy needs no `--yes` (but still needs user authorization), while a drifted copy needs `--force --yes` — `--yes` alone does not override drift. The TUI always confirms first; do not infer CLI gates from TUI behavior. Success shapes: install `data.installed[]`, update `data.updated[]` (deduplicated skill names; per-target paths live in `data.installed[]`), uninstall `data.removed[]`. `updated`/`current` are skill-name summaries — verify each target via `installed`/`missing`/`failed`/`conflicts` and `skills list`, not the exit code alone; `missing` only appears once the application phase is reached.

## NovelAI-compatible requests

Read [references/novelai.md](references/novelai.md) before configuring or dispatching NovelAI-compatible work. Keep encoding approval separate from generation approval, including batches; no hidden retries or preparation. Unknown outcomes may already be charged. Preserve explicit image roles and private-cache provenance. Offline tests do not establish live service compatibility.
