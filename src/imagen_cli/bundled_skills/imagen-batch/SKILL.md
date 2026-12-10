---
name: imagen-batch
version: 1.4.0
description: Use when submitting multiple Imagen image requests, choosing provider concurrency, inspecting batch child jobs, or handling partial batch failures.
---

# Imagen batch requests

Explain scope, approvals, progress, and results in the user's language. Keep CLI syntax, JSON keys, status values, model/profile IDs, and each user-approved prompt's language unchanged.

Each batch child is an independent turn/job; one child's failure does not overwrite another's results. Judge success per child, including its saved artifacts.

## Submitting: execution, not planning

`batch submit` approves and executes child requests; it does not merely create reviewable plans. Confirm all prompts, endpoints, models, counts, and potential costs before submitting, and never switch provider to make a batch work. OpenAI-compatible endpoints are the primary setup; Gemini native is optional and must be explicitly selected through the configured profile.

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

Read the returned `data.batch.id`, `data.summary`, and `data.children[]` (each child has `job_id`/`state`/`remote_state`/`local_save_state`/`actual_count`/`requested_count`/`saved_artifact_count` — there is no per-child `data` and no artifact IDs here; use `job get JOB_ID` for `data.artifacts[]`). `--input-json -` reads the same requests JSON from stdin. Set concurrency in exactly one place: either the JSON `concurrency` field or `--concurrency` — both together are rejected. Range 1–8, default 2, at most 100 requests per batch; the CLI does not auto-clamp to unknown endpoint limits, so stay conservative when limits are unclear. A `null` cost is unknown, not free.

Give every child its **own session**. All children are frozen and approved up front, and each plan binds the session version; publishing the first child advances that version, so a second child planned against the same session can conflict at publish time (possibly after earlier children already dispatched, with no batch id returned). Lowering concurrency does not re-freeze later children. For one continuous conversation, plan/approve/execute children sequentially instead of batching them. If submission errors without a batch id, look up existing turns/jobs in the original sessions before deciding anything; never resubmit the whole batch.

For a cost preview only, create individual unapproved `generate`/`edit` plans per the `imagen` workflow; do not call `batch submit`, approve, or execute them. Available costs may remain unknown.

## Per-child parameters

Use the selected profile's route for each child; a mixed-provider batch has no shared geometry default. This build dispatches `openai/images`, `gemini/generate_content`, and `novelai/generate_image`; a catalog entry on any other route is not executable.

| Child route | Top-level fields | `count` |
|---|---|---|
| `openai/images` | `size`, e.g. `1536x864` on `gpt-image-2*`, or `auto`; `provider_params: {"quality": "xhigh"}` on `gpt-image-2.5*` | 1–10 |
| `gemini/generate_content` | `aspect_ratio`, e.g. `16:9`; `image_size`, e.g. `2K` for `gemini-3.1-flash-image`; omit `size` | 1 |
| `novelai/generate_image` | NovelAI rules (see its reference); no shared geometry default | per NovelAI reference |

Keep geometry and count at the top level; put OpenAI quality inside `provider_params`. Omit unspecified fields rather than sending empty strings or `null`. Gemini `2k` is invalid (uppercase `K`); never silently reduce count or change requested parameters. **REQUIRED SUB-SKILL:** use `imagen` and its linked workflows for model-specific size/tier limits, retired IDs, and planning.

For preview, write each child object to its own JSON file and run `imagen generate --input-json child.json --dry-run --agent` (use `edit` for edit children). Check exit code and `status=planned`, then present `data.plan.normalized_parameters`, target, and available costs. A refused child has no executable plan. Neither `batch submit` nor `--async` is a preview command.

## Inspect, wait, recover

```bash
imagen batch get bat_... --agent
imagen batch wait bat_... --timeout 600 --agent
```

`batch wait` observes only; it does not retry, and a finished `wait` timeout returns `wait_timeout` with the current `data` still attached — a timeout is not a failure. `partial_success` exits non-zero but keeps saved results, and it can include an `unknown` child, so never treat the aggregate as a clean bill of health. Judge each child via `data.children[].job_id` and `job get` (`data.artifacts[]`): a child counts only when its request succeeded *and* its artifacts are saved. Replan only definitely-failed children (failed, not unknown, nothing recoverable already returned) with fresh authorization. For `unknown`, `outcome_unknown`, or `accepted_maybe=true`, stop creation and inspect the corresponding job's local facts before asking the user.

## NovelAI-compatible requests

Read [../imagen/references/novelai.md](../imagen/references/novelai.md) before configuring or dispatching NovelAI-compatible work. Keep encoding approval separate from generation approval, including batches; no hidden retries or preparation. Unknown outcomes may already be charged. Preserve explicit image roles and private-cache provenance. Offline tests do not establish live service compatibility.
