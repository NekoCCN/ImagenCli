# Remote worker environments

One worker image, two clouds. The same checkout can drive both control planes
through `imagen deploy`: `deploy status` is read-only, `deploy update` prints a
plan and needs `--accept`, `deploy build` builds one image explicitly, and
`deploy secret set` stores a key privately. `deploy remove` is the only command
that destroys cloud state and needs both `--accept` and `--yes`.

Two images are built from this checkout. `--image-target worker` produces the
base HTTP worker; `--image-target salad-queue` layers the vendor Queue Worker
binary on top of it and needs `--salad-queue-worker-url-ref`, because that binary
is not redistributable and is deliberately not fetched from a hard-coded URL.
Pushing to a private registry needs `--registry-user-ref` and
`--registry-password-ref`; the password reaches `docker login` on stdin and is
redacted from any error text.

`--matting-runtime gpu` installs `onnxruntime-gpu` plus the pip CUDA/cuDNN
wheels instead of the CPU-only runtime. It is not faster by default: a small
image on a small card spends more time copying than computing, and a card under
roughly 8 GB cannot hold BiRefNet-lite at 1024x1024. Measure with
`imagen matting doctor --backend cuda` before promising a speedup.

After a push, the manifest is rewritten so every layer carries the OCI media
type. Docker's legacy builder labels its own layers with the Docker type on top
of an OCI base image, and Modal's unpacker rejects that mix with
`layer data is an unsupported mediatype`. Only the label changes.

`deploy update` on Salad sends a JSON merge patch (`PATCH` with
`application/merge-patch+json`). `PUT` on the same path answers 405. When the
group is stopped, the update starts it, because a merge patch alone never
resumes a group.

The worker image bakes the pinned matting weights (`IMAGEN_MATTING=1`, on by
default) so a job never downloads them at request time. Set `IMAGEN_MATTING=0`
for a watermark-only image. `/v1/meta` reports `capabilities.matte`, which is
true only when the ONNX runtime and every pinned weight are present. The manual steps
below remain the reference for what those commands run. Deployment tooling is an optional extra, so a
normal `imagen` install never pulls in the Modal SDK:

```bash
# Repository checkout. The deploy/ files are not shipped inside the wheel, so
# deployment always runs from a clone.
uv sync --extra deploy --extra ai-onnx
.venv/bin/modal --version
```

`uv sync` is exact: it removes extras you leave out. Name every extra you use
on the same command line.

SaladCloud needs no Python package here. Container groups are created in its
portal (or REST API), and queue mode downloads the vendor Queue Worker binary
at image build time. See `deploy/salad/README.md`.

## Build the image once

```bash
docker build -f deploy/worker/Dockerfile \
  --build-arg IMAGEN_FROM_SOURCE=1 \
  -t imagen-worker:dev .
```

`IMAGEN_FROM_SOURCE=1` installs the checked-out source; without it the image
installs `imagen-cli` from PyPI. Smoke-test the endpoints before deploying. The
worker binds `::` because the Salad Container Gateway is IPv6-only, and Docker's
`-p` mapping is IPv4, so a published port cannot reach it; use host networking
and IPv6:

```bash
docker run --rm --network host \
  -e IMAGEN_WORKER_TOKEN=test-token \
  -e IMAGEN_WORKER_STATE_MODE=single-replica-sync \
  imagen-worker:dev
curl -fsS "http://[::1]:8000/healthz"
curl -fsS -H "Authorization: Bearer test-token" "http://[::1]:8000/v1/meta"
```

`--network host` is Linux-only. On Docker Desktop, run the checks inside the
container instead: `docker run --rm imagen-worker:dev ...` followed by
`docker exec <id> python -c "import urllib.request as u;
print(u.urlopen('http://[::1]:8000/healthz').read())"`.

## Published dev image

`ghcr.io/nekoccn/imagen-worker:dev` is built from this checkout (amd64) and is a
public package, so Modal and Salad can pull it without registry credentials.
Verify anonymous access with:

```bash
token=$(curl -s "https://ghcr.io/token?service=ghcr.io&scope=repository:nekoccn/imagen-worker:pull" | jq -r .token)
curl -fsS -H "Authorization: Bearer $token" \
  -H "Accept: application/vnd.oci.image.manifest.v1+json" \
  https://ghcr.io/v2/nekoccn/imagen-worker/manifests/dev >/dev/null
```

## Existing workers and Colab

Skip deployment for an existing compatible endpoint. Register it with
`imagen remote add worker --endpoint https://worker.example --credential-ref env:IMAGEN_WORKER_TOKEN`.
For Salad Container Gateway add `--gateway-credential-ref env:SALAD_API_KEY`;
this API key does not replace the worker bearer token.

For Colab, install the [official CLI](https://github.com/googlecolab/google-colab-cli)
locally. Run `colab sessions` in your terminal to complete OAuth if prompted and
check the session name. Imagen reuses that login; it never asks for a Google token.
Use an existing session with the matching Imagen wheel installed in the kernel:

```bash
imagen remote colab notebook --session existing-gpu
imagen remote status notebook
```

This is a session name, not an Imagen session ID or an HTTP endpoint. Do not pass
tokens. Registration does not provision a GPU, install dependencies, keep a session
alive or provide durable storage. Recheck availability after runtime resets.
Each Colab input and output is limited to 64 MiB. The bridge uses temporary files
under `/content`; after a disconnect check the runtime for leftover `imagen-*`
files. A timeout is not proof of cancellation. Check the session before retrying.
Video jobs on HTTP workers require asynchronous mode, not `single-replica-sync`.

Provision the operation's dependencies before use: compatible runtime and pinned
weights for super-resolution/resampling or matting, and the relevant raiw extras,
video codecs and model files for video processing. Registration alone does not
guarantee those capabilities. Check worker metadata and resource/time limits.
Only send individual artifacts after reviewing the destination, model license and
`data.job_digest`; `--accept-remote DIGEST` approves that request. Directory batches
stay local. Hosted API model routing is separate from worker inference.

### Request hardware or check an existing GPU

`deploy update` requests hardware. The TUI filters choices by vendor. Modal
also accepts a custom specification. Salad requires exactly one matching GPU
class in the organization (`RTX-3090`, `RTX-3090-TI` or `RTX-4090`). These
previews don't reserve capacity. Review the plan before adding `--accept`.

```bash
imagen deploy update --vendor modal --image IMAGE --modal-gpu L4
imagen deploy update --vendor salad --name worker --image IMAGE --salad-gpu RTX-4090 \
  --salad-org ORGANIZATION --salad-project PROJECT --salad-key-ref env:SALAD_API_KEY
```

For an existing endpoint, `imagen remote status notebook` refreshes `gpu_vendor`,
`gpu_name` and `gpu_vram_mb`. Use `imagen matting run ARTIFACT_ID --remote notebook --remote-gpu T4`
to require a T4 on that Colab session. The requirement is part of the upload
digest. Imagen checks the registered model and probes again before upload.
If the provider or model is unknown or mismatched, select a matching endpoint
and review a new plan. Imagen won't provision a runtime or switch GPUs.

## Modal

Authentication is interactive and belongs to your browser session. Check for an
existing profile first; otherwise run `modal setup` yourself so the token lands
in `~/.modal.toml` and never in this repository:

```bash
.venv/bin/modal token info     # exits non-zero when no profile is configured
.venv/bin/modal setup          # opens a browser; prints a URL when it cannot
```

Create the worker secret. The token value must match the one the client will
send as `Authorization: Bearer`. `deploy/env.example` lists the variables; a
real local file such as `deploy/.env.local` (git-ignored, mode 0600) can be read
without putting values on a command line. Select **only** the worker key so
unrelated credentials in that file never leave the machine:

```python
# once in the repository checkout, with the deploy extra installed
from pathlib import Path
import modal
lines = Path("deploy/.env.local").read_text().splitlines()
token = next(line.split("=", 1)[1] for line in lines if line.startswith("IMAGEN_WORKER_TOKEN="))
modal.Secret.objects.create("imagen-worker-auth", {"IMAGEN_WORKER_TOKEN": token})
```

The Hugging Face secret is optional because its value is not generated here and
most models are not gated:

```bash
.venv/bin/modal secret create imagen-hf HF_TOKEN=<hugging-face-token>
```

`imagen-hf` is only attached when `IMAGEN_HF_SECRET=imagen-hf` is set during
deploy. Then deploy and note the printed web URL; the ASGI app is served at its
root. This example requests a `T4`. The app scales to zero when idle:

```bash
IMAGEN_WORKER_IMAGE=ghcr.io/nekoccn/imagen-worker:dev \
IMAGEN_MODAL_GPU=T4 \
  .venv/bin/modal deploy deploy/modal_app.py
```

The first deploy creates the `imagen-hf-cache` and `imagen-jobs` volumes. To
register the endpoint, export the bearer token in the current shell first
(`imagen remote add` probes `/v1/meta` immediately):
```bash
export IMAGEN_WORKER_TOKEN=<bearer-token>
imagen remote add modal \
  --endpoint https://<workspace>--imagen-worker-web.modal.run \
  --credential-ref env:IMAGEN_WORKER_TOKEN
imagen remote status modal
```

### Invisible watermark runs

`watermark.invisible` needs the `qwen-zimage` stack: Qwen-Image-2512 (20B), its
Canny ControlNet, the Lightning LoRA, Z-Image-Turbo and SAM. The first run
downloads roughly 60 GB into `imagen-hf-cache`; later runs reuse it.

For `qwen-zimage` and `qwen21-zimage`, an estimate above reported total VRAM
triggers a warning, not a hard limit. `--cpu-offload` moves weights to host RAM
and warns about that separate risk. Neither a GPU match nor the absence of a
warning guarantees enough free memory. Size both resources for the workload.
Example deployment settings:

```bash
IMAGEN_WORKER_IMAGE=ghcr.io/nekoccn/imagen-worker@sha256:<digest> \
IMAGEN_MODAL_GPU=A10 IMAGEN_MODAL_MEMORY_MB=32768 IMAGEN_MODAL_CPU=8 \
  .venv/bin/modal deploy deploy/modal_app.py
```

Pin the image by digest: Modal caches built images per image definition, so a
moving tag can keep resolving to an older cached build. Shared-volume mode
returns `202` before the job runs, and `max_containers=1` keeps every poll on the
same process.

## SaladCloud

1. Push `imagen-worker:dev` to a registry the container group can pull. Pushing
   and creating cloud resources are outward-facing actions; do them only after
   explicit authorization.
2. Create a container group from that image with:
   - HTTP port `8000`, health check `GET /healthz`
   - replicas `1` for `single-replica-sync` (the worker allows one job at a
     time; a second concurrent request gets `429`)
   - environment: `IMAGEN_WORKER_TOKEN`,
     `IMAGEN_WORKER_STATE_MODE=single-replica-sync`, `IMAGEN_JOBS_ROOT=/jobs`,
     plus optional metadata such as `IMAGEN_WORKER_VERSION`,
     `IMAGEN_CLI_VERSION`, `IMAGEN_RAIW_VERSION`, `IMAGEN_WORKER_DIGEST`,
     `IMAGEN_WORKER_PROVIDERS=cuda`

   The Container Gateway reaches containers over IPv6, so the image binds
   `::` via uvicorn (see `deploy/worker/Dockerfile`). A command override that
   binds `0.0.0.0` makes every gateway request return `503`. For the same
   reason, Docker's IPv4 `-p` mapping cannot reach a running worker: when you
   smoke-test locally, use `--network host` and `http://[::1]:8000`, or run the
   checks inside the container with `docker exec`.
3. Register the gateway URL. Salad's Container Gateway authenticates with a
   Salad API key in addition to the worker's own bearer token:

```bash
export SALAD_API_KEY=<salad-api-key>
imagen remote add salad \
  --endpoint https://<group>.salad.cloud \
  --credential-ref env:IMAGEN_WORKER_TOKEN \
  --gateway-credential-ref env:SALAD_API_KEY
imagen remote status salad
```

A large image can sit in `downloading` at 100% while the node pulls slowly, or
loop between `allocating` and `downloading`; Salad's troubleshooting guide blames
node network conditions and suggests reallocating the instance. The deploy helper
does not reallocate on its own, because that changes where the job may run.

Queue mode (long jobs) needs the vendor Queue Worker binary and a queue name;
build it with `deploy/salad/queue-worker.Dockerfile` and follow
`deploy/salad/README.md`.

## Credentials

`imagen` stores only `env:NAME` references in its config; the values stay in
your shell and are never copied into the config file or the job database. Use
`deploy/env.example` as the checklist and keep real values out of the
repository. `deploy/.env.local` is git-ignored if you prefer a file.

## Verify

```bash
curl -fsS "$ENDPOINT/healthz"
curl -fsS "$ENDPOINT/readyz"
curl -fsS -H "Authorization: Bearer $IMAGEN_WORKER_TOKEN" "$ENDPOINT/v1/meta"
```

`/readyz` returns non-200 until the jobs directory exists (Modal volume or the
container's `/jobs`). `/v1/meta` reports `state_mode`, `gpu`, `raiw_version`,
`max_attempts` and the worker digest.

## Acceptance run against a real endpoint

Layer 1 (offline contract tests, `tests/fault/test_worker_watermark_contract.py`)
proves the parameter translation without a network. This section is the one-time
real-GPU acceptance. Run it after layer 1 is green, and expect it to cost money.

1. Environment: `IMAGEN_WORKER_IMAGE` (the tag you built), `IMAGEN_MODAL_GPU=L4`,
   and the `imagen-worker-auth` secret holding `IMAGEN_WORKER_TOKEN`.
2. `modal deploy deploy/modal_app.py` — the image overlays `deploy/worker/app.py`,
   `src/imagen_cli/remote/worker_cli.py` and `src/imagen_cli/application/matting.py`,
   so the run exercises the checked-out code, not only what the base image baked in.
3. Register the endpoint without printing the token:

   ```bash
   imagen remote add modal --endpoint "$ENDPOINT" --credential-ref env:IMAGEN_WORKER_TOKEN
   imagen remote status modal
   ```

4. The first submission returns `approval_required` with a `job_digest`. Rerun the
   same command with `--accept-remote DIGEST`. This two-phase step is what records
   consent for uploading the image; doing it once per distinct payload is expected.
5. Run the operations in this order and record `status`, elapsed time, `raiw_version`
   and the output `sha256` for each: `watermark identify`, `watermark metadata --remove`,
   `watermark visible`, `watermark erase --region ...`, `watermark classify`,
   `watermark invisible`, `watermark all`, then `matting run --remote modal --backend cuda`.
6. Pass criteria: every sync operation returns `succeeded`; `invisible` and `all`
   return `succeeded` through the async path; `raiw_version` is `0.53.0`;
   `visible` and `all` report at least one mark; every output `sha256` differs from
   the source; the matte artifact has an alpha channel.
7. Stop at the first failure. Keep the raw JSON, do not retry, and do not add more
   requests: each retry is billed. Target under $0.50 for the whole run.
