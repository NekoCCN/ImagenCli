---
name: imagen-batch
version: 1.5.0
description: Use for independent Imagen generation or edit requests, provider concurrency, batch child jobs, and partial batch failures.
---

# Imagen batch requests

Explain scope, approvals, progress, and results in the user's language. Keep CLI syntax, JSON keys, status values, model/profile IDs, and each user-approved prompt's language unchanged.

## Choose the workflow

For local postprocessing, use `image batch` from `imagen-assets` instead of submitting creation requests. Reuse the same output directory to resume. Check the per-file results before retrying. Remote jobs must be reconciled by ID before any new submission.
For `generative` steps confirm license consent for the whole batch. One mask applies to every input and must match each image at that step. Use separate runs for different masks.

| Situation | Next step |
|---|---|
| Already submitted, even if no batch ID came back | [Inspect and recover](#inspect-and-recover). Never resubmit the whole batch. |
| One prompt combines several images, or requests several variations | Use one [ordered edit](../imagen/SKILL.md#one-ordered-edit) for shared inputs. `count` selects outputs per request. Don't split by file. |
| Independent provider requests | Prepare one session per child below. Each gets its own turn and job. |
| One conversation or edits that depend on earlier results | Use `imagen` to run and verify each requested turn before the next. |
| Cost estimate or input check only | [Preview each child](#preview-each-child) and stop. |
| Local files, contact sheets, or watermark directory batches | Use `imagen-assets`. For bulk conversion, compression or resizing, choose `image export --directory`, never `batch submit`. |

## Prepare independent requests

**CLI `batch submit` requires `--yes` after authorization for the entire batch.** It sends real requests. A direct request for a single image already authorizes that one generation or edit, even with many inputs or an unknown price. Use `imagen` for it, not a batch.

1. Pin `--workspace DIR` and check each session with `session show`. Use a **distinct resolved session** for every child. Lookup checks ID before name. Two aliases for the same ID cause `validation_error` (exit 2) before planning or dispatch. Lowering concurrency won't help because the CLI freezes all session versions up front.
2. Use each explicit provider choice or its session default. Ask which provider only if unresolved. Never switch providers to make a batch work. Resolve supplied attachments yourself without asking users for paths or IDs. For NovelAI, read [../imagen/references/novelai.md](../imagen/references/novelai.md) first. Preserve image roles and private-cache provenance. Approve Vibe encoding separately. No hidden preparation or retries.
3. Put 1 to 100 child objects in `requests.json`. Set concurrency once, either `concurrency` in JSON or `--concurrency` on the command line. Providing both fails validation. The range is 1 to 8, default 2. Choose conservatively because the CLI can't infer unknown endpoint limits.

Example: one composite and one independent generation. Replace the session IDs, profiles, models, sources and prompts with the user's choices. Use PNG, JPEG or WebP for OpenAI and Gemini inputs. Batch JSON never infers `edit`. Specify `operation` and prefix every primary source with `file:` or `artifact:`.

```json
{
  "concurrency": 2,
  "requests": [
    {
      "schema_version": 1,
      "operation": "edit",
      "session": "ses_FIRST",
      "profile": "studio",
      "model": "gpt-image-2",
      "inputs": ["file:subject.png", "file:background.png"],
      "prompt": "Place the subject from image 1 on the background from image 2.",
      "count": 1
    },
    {
      "schema_version": 1,
      "operation": "generate",
      "session": "ses_SECOND",
      "profile": "studio",
      "model": "gpt-image-2",
      "prompt": "A blank white poster on a brick wall.",
      "count": 1
    }
  ]
}
```

### Per-child parameters

Use the selected profile's route for each child; a mixed-provider batch has no shared geometry default. This build dispatches `openai/images`, `gemini/generate_content`, and `novelai/generate_image`; a catalog entry on any other route is not executable.

| Child route | Top-level fields | `count` |
|---|---|---|
| `openai/images` | `size`, e.g. `1536x864` on `gpt-image-2*`, or `auto`; `provider_params: {"quality": "xhigh"}` on `gpt-image-2.5*` | 1 to 10 |
| `gemini/generate_content` | `aspect_ratio`, e.g. `16:9`; `image_size`, e.g. `2K` for `gemini-3.1-flash-image`; omit `size` | 1 |
| `novelai/generate_image` | NovelAI rules (see its reference); no shared geometry default | per NovelAI reference |

Keep geometry and count at the top level; put OpenAI quality inside `provider_params`. Omit unspecified fields rather than sending empty strings or `null`. Gemini `2k` is invalid (uppercase `K`); never silently reduce count or change requested parameters. **REQUIRED SUB-SKILL:** use `imagen` and its linked workflows for model-specific size/tier limits, retired IDs, and planning.

## Preview each child

`batch submit` doesn't accept `--dry-run`. Never use `--async` for preview. Ordinary `generate` and `edit` execute immediately. Write each child object to its own private JSON file and keep `--dry-run` on each preview:

```bash
imagen edit --input-json first.json --dry-run --agent
imagen generate --input-json second.json --dry-run --agent
```

Use `imagen edit` for edit children. Per-child `--dry-run` is offline and **does not dispatch**, but it is **not read-only**. It writes the frozen plan and stages `file:` inputs. To avoid changing the active workspace, use an isolated `--workspace` with the required sessions, profiles, and inputs available.

Check the exit code and `status=planned`. Review each session and prompt, then the ordered edit sources against `data.plan.input_hashes`, target, model, `normalized_parameters` and cost. Apply [input limits](../imagen/SKILL.md#one-ordered-edit) per child. `generate` takes no primary inputs. Never drop a source or switch routes to fit. Leave previews unapproved. Submission plans the children again, so recheck files and settings before dispatch. If anything changed, preview again and renew consent.

## Submit once after authorization

Confirm every prompt, input upload, endpoint, model, count, and potential charge. A `null` cost is unknown, not free. Only after explicit authorization for the entire batch, run:

```bash
imagen batch submit --input-json requests.json --yes --agent
```

`--input-json -` reads the same JSON from stdin. Record `data.batch.id`, `data.summary`, and `data.children[]` even on nonzero exit when available.

## Inspect and recover

**No batch ID?** A child may already have run or saved output before the CLI recorded the batch. Inspect each original session with `session show`, then use `job get` on the corresponding jobs. Don't submit again to obtain an ID.

With a batch ID, inspect the batch first, then each job and its original session:

```bash
imagen batch get bat_... --agent
imagen batch wait bat_... --timeout 600 --agent
imagen job get JOB_ID --agent
imagen session show SESSION_ID --agent
```

1. **Batch state:** outer `succeeded` from `batch get` means the query worked. Check `data.summary.state` for `running`. `batch wait` observes without retrying. `wait_timeout` includes current `data` and doesn't mean the children failed.
2. **Execution and save:** inspect `data.children[]` in request order. Compare `state`, `remote_state`, `local_save_state`, `requested_count`, `actual_count`, and `saved_artifact_count`. Each row has `job_id`, no nested `data` or artifact IDs. Use `job get JOB_ID` for `data.artifacts[]` and verify the saved images with `imagen-assets`.
3. **Session publication:** check the matching turn in `session show` at `data.turns[].publication_state`. A saved job with `conflict` hasn't published to the session. Keep the output and resolve or fork the existing turn instead of regenerating.

`partial_success` exits nonzero and retains saved results. It can include an `unknown` child. Report each child separately:

- `unknown`, `outcome_unknown`, or `accepted_maybe=true`: stop creation, inspect local job facts, and disclose possible charges. Don't retry automatically.
- Persisted response or staged output: follow `imagen` job recovery with `job fetch` or `job reconcile`, then recheck publication.
- Definite failure with nothing recoverable: replan only that child and obtain fresh authorization before execution.
