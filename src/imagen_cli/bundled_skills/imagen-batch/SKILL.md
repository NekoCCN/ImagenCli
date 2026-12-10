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
      "session": "ses_REPLACE",
      "profile": "USER_SELECTED_PROFILE",
      "prompt": "USER_APPROVED_PROMPT_1",
      "count": 1
    },
    {
      "schema_version": 1,
      "operation": "generate",
      "session": "ses_REPLACE",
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

Read `data.batch.id` and each child's `data` results. `--input-json -` reads the same requests JSON from stdin. All children are validated offline before submission; any invalid input rejects the batch. Effective concurrency is bounded by the requested value, 8, and declared provider limits. A `null` cost is unknown, not free. For a cost preview only, create individual unapproved `generate`/`edit` plans per the `imagen` workflow; do not call `batch submit`, approve, or execute them. Available costs may remain unknown.

## Per-child parameters

Use the selected profile's route for each child; a mixed-provider batch has no shared geometry default. This build dispatches only `openai/images` and `gemini/generate_content`; a catalog entry on another route is not executable.

| Child route | Top-level fields | `count` |
|---|---|---|
| `openai/images` | `size`, e.g. `1536x864` on `gpt-image-2*`, or `auto`; `provider_params: {"quality": "xhigh"}` on `gpt-image-2.5*` | 1–10 |
| `gemini/generate_content` | `aspect_ratio`, e.g. `16:9`; `image_size`, e.g. `2K` for `gemini-3.1-flash-image`; omit `size` | 1 |

Keep geometry and count at the top level; put OpenAI quality inside `provider_params`. Omit unspecified fields rather than sending empty strings or `null`. Gemini `2k` is invalid (uppercase `K`); never silently reduce count or change requested parameters. **REQUIRED SUB-SKILL:** use `imagen` and its linked workflows for model-specific size/tier limits, retired IDs, and planning.

For preview, write each child object to its own JSON file and run `imagen generate --input-json child.json --dry-run --agent` (use `edit` for edit children). Check exit code and `status=planned`, then present `data.plan.normalized_parameters`, target, and available costs. A refused child has no executable plan. Neither `batch submit` nor `--async` is a preview command.

## Inspect, wait, recover

```bash
imagen batch get bat_... --agent
imagen batch wait bat_... --timeout 600 --agent
```

`batch wait` observes only; it does not retry. Never resubmit the entire batch automatically after partial failure. Replan only definitely-failed children with fresh authorization. For `unknown`, `outcome_unknown`, or `accepted_maybe=true`, stop creation and inspect the corresponding job's local facts before asking the user.

## NovelAI-compatible requests

Read [../imagen/references/novelai.md](../imagen/references/novelai.md) before configuring or dispatching NovelAI-compatible work. Keep encoding approval separate from generation approval, including batches; no hidden retries or preparation. Unknown outcomes may already be charged. Preserve explicit image roles and private-cache provenance. Offline tests do not establish live service compatibility.
