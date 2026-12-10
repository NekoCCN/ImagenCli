---
name: imagen-batch
version: 1.4.1
description: Use when submitting multiple Imagen image requests, choosing provider concurrency, inspecting batch child jobs, or handling partial batch failures.
---

# Imagen batch requests

Explain scope, approvals, progress, and results in the user's language. Keep CLI syntax, JSON keys, status values, model/profile IDs, and each user-approved prompt's language unchanged.

Each batch child is an independent turn/job; one child's failure does not overwrite another's results. Judge success per child, including its saved artifacts.

## Submitting: execution, not planning

CLI `batch submit` validates all children offline, then approves and executes them directly — it does not stop at reviewable plans. In the TUI command palette (`:` → `batch submit`), submitting the form validates the inputs and opens a dispatch confirmation dialog (defaulting to No) showing the request count and charge notice before running `batch submit`. Confirm all prompts, endpoints, models, counts, and potential costs before submitting, and never switch provider to make a batch work. OpenAI-compatible endpoints are the primary setup; Gemini native is optional and must be explicitly selected through the configured profile.

Prepare a JSON file with a `requests` array and `concurrency` from 1 to 8:

```json
{
  "concurrency": 2,
  "requests": [
    {
      "schema_version": 1,
      "operation": "generate",
      "session": "ses_FIRST",
      "profile": "USER_SELECTED_PROFILE",
      "prompt": "USER_APPROVED_PROMPT_1",
      "count": 1
    },
    {
      "schema_version": 1,
      "operation": "generate",
      "session": "ses_SECOND",
      "profile": "USER_SELECTED_PROFILE",
      "prompt": "USER_APPROVED_PROMPT_2",
      "count": 1
    }
  ]
}
```

```bash
imagen batch submit --input-json requests.json --agent
```

`--input-json -` reads the same requests JSON from stdin instead of a file.

Read the returned `data.batch.id`, `data.summary`, and `data.children[]` (each child has `job_id`/`state`/`remote_state`/`local_save_state`/`actual_count`/`requested_count`/`saved_artifact_count` — there is no per-child `data` and no artifact IDs here; use `job get JOB_ID` for `data.artifacts[]`). Set concurrency in exactly one place: either the JSON `concurrency` field or `--concurrency` — both together are rejected. Range 1–8, default 2, at most 100 requests per batch; the CLI does not auto-clamp to unknown endpoint limits, so stay conservative when limits are unclear. A `null` cost is unknown, not free.

Give every child its own **distinct resolved session**: `batch submit` resolves each child's `session` reference (by ID or name, using the same ID-first lookup as creation preflight) and refuses the batch offline (`validation_error`, exit 2) before any child is planned, frozen, or dispatched if two children resolve to the same session ID (for example, one using `ses_...` and another using that session's name). All children are frozen and approved up front against their session versions, so lowering concurrency does not re-freeze later children; for one continuous conversation, plan, approve, and execute children sequentially instead of batching them. If submission errors without a batch id, earlier children may already be dispatched or saved — recover from the original sessions' turns/jobs (`session show`, `job get`); never resubmit the whole batch.

For a cost preview only, create individual unapproved `generate`/`edit` plans per the `imagen` workflow; do not call `batch submit`, approve, or execute them. Available costs may remain unknown.

## Per-child parameters

Use the selected profile's route for each child; a mixed-provider batch has no shared geometry default. This build dispatches `openai/images`, `gemini/generate_content`, and `novelai/generate_image`; a catalog entry on any other route is not executable.

| Child route | Top-level fields | `count` |
|---|---|---|
| `openai/images` | `size`, e.g. `1536x864` on `gpt-image-2*`, or `auto`; `provider_params: {"quality": "xhigh"}` on `gpt-image-2.5*` | 1–10 |
| `gemini/generate_content` | `aspect_ratio`, e.g. `16:9`; `image_size`, e.g. `2K` for `gemini-3.1-flash-image`; omit `size` | 1 |
| `novelai/generate_image` | NovelAI rules (see its reference); no shared geometry default | per NovelAI reference |

Keep geometry and count at the top level; put OpenAI quality inside `provider_params`. Omit unspecified fields rather than sending empty strings or `null`. Gemini `2k` is invalid (uppercase `K`); never silently reduce count or change requested parameters. **REQUIRED SUB-SKILL:** use `imagen` and its linked workflows for model-specific size/tier limits, retired IDs, and planning.

For preview, `batch submit` itself does not accept `--dry-run` (neither `batch submit` nor `--async` is a preview command). Write each child object to its own JSON file and run a per-child dry run:

```bash
imagen generate --input-json child.json --dry-run --agent
```

Use `imagen edit` for edit children. Per-child `--dry-run` is offline and **does not dispatch**, **but it is not read-only**: it still writes the frozen plan into the workspace and stages any `file:` inputs, so pass an isolated `--workspace` when previews must not write to the active workspace. Check exit code and `status=planned`, then present `data.plan.normalized_parameters`, target, and available costs. A refused child has no executable plan.

## Inspect, wait, recover

```bash
imagen batch get bat_... --agent
imagen batch wait bat_... --timeout 600 --agent
```

`batch wait` observes only; it does not retry, and a finished `wait` timeout returns `wait_timeout` with the current `data` still attached — a timeout is not a failure. `partial_success` exits non-zero but keeps saved results, and it can include an `unknown` child, so never treat the aggregate as a clean bill of health. Three different facts, checked in order:

1. **Query** — `batch get` returning outer `succeeded` only means the batch record was found; `data.summary.state` can still be `running`. Never stop waiting on `batch get`'s exit code alone.
2. **Execution/save** — per child via `data.children[].job_id` and `job get` (`data.artifacts[]`): succeeded *and* saved is required.
3. **Session publication** — `session show` / `data.turns[].publication_state`: a saved job whose turn is in `conflict` is **not** in the session yet. Keep the existing output; resolve or fork the existing turn instead of regenerating. Do not resubmit a saved-but-unpublished child.

Replan only definitely-failed children (failed, not unknown, nothing recoverable already returned) with fresh authorization. For `unknown`, `outcome_unknown`, or `accepted_maybe=true`, stop creation and inspect the corresponding job's local facts before asking the user.

## NovelAI-compatible requests

Read [../imagen/references/novelai.md](../imagen/references/novelai.md) before configuring or dispatching NovelAI-compatible work. Keep encoding approval separate from generation approval, including batches; no hidden retries or preparation. Unknown outcomes may already be charged. Preserve explicit image roles and private-cache provenance. Offline tests do not establish live service compatibility.
