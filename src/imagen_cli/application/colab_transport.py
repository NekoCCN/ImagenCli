"""One synchronous dispatch to an existing google-colab-cli session."""

import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
import uuid
from contextlib import ExitStack, suppress
from pathlib import Path
from typing import Any

from imagen_cli.contract import reject_client_paths
from imagen_cli.remote import worker_cli

_READ_ONLY = {"watermark.identify", "watermark.classify", "watermark.video.identify"}
_SUCCESS = {"succeeded", "cleaned", "partial", "unvalidated", "no_watermark"}
_LIMIT = 64 * 1024 * 1024

# exec -f runs in /content, not alongside the local script. Only generated hex
# identifiers enter the cell (which the CLI logs); parameters travel as data.
_SCRIPT = """
def _imagen_run(tag, digest):
    import json, tempfile
    from hashlib import sha256
    from importlib.metadata import version
    from pathlib import Path
    from imagen_cli.remote import worker_cli

    prefix = '/content/' + tag
    result = Path(prefix + '.json')
    if not digest:
        reply = worker_cli.handle({'schema_version': 1, 'operation': 'probe'})
        reply['worker_digest'] = sha256(Path(worker_cli.__file__).read_bytes()).hexdigest()
        reply['imagen_cli_version'] = version('imagen-cli')
    else:
        manifest = Path(prefix + '.request')
        source = Path(prefix + '.input')
        raw = manifest.read_bytes()
        manifest.unlink()
        data = source.read_bytes()
        source.unlink()
        if sha256(raw).hexdigest() != digest:
            raise ValueError('invalid manifest')
        job = json.loads(raw)
        if 'required_gpu' in job:
            from imagen_cli.application.gpu import verify_gpu
            try:
                verify_gpu(job.pop('required_gpu'), 'colab', worker_cli.gpu_info().get('gpu_name'))
            except ValueError:
                result.write_text(json.dumps({'status': 'failed', 'tag': tag}))
                return
        if len(data) != job.pop('size') or sha256(data).hexdigest() != job['input_sha256']:
            result.write_text(json.dumps({'status': 'failed', 'tag': tag}))
            return
        with tempfile.TemporaryDirectory() as tmp:
            ext = '.mp4' if job['operation'].startswith('watermark.video.') else '.png'
            image = Path(tmp) / ('input' + ext)
            image.write_bytes(data)
            output = Path(tmp) / ('output' + ext)
            readonly = job.pop('readonly')
            reply = worker_cli.handle(dict(job, input=str(image),
                                           output=None if readonly else str(output)))
            reply.pop('output', None)
            if not readonly and output.is_file() and not output.is_symlink():
                reply['size'] = output.stat().st_size
                if reply['size'] <= 67108864:
                    with Path(prefix + '.output').open('xb') as dest:
                        dest.write(output.read_bytes())
    reply.pop('error', None)
    reply['tag'] = tag
    with result.open('x') as dest:
        json.dump(reply, dest, allow_nan=False)

_imagen_run('TAG', 'DIGEST')
del _imagen_run
"""


def _session(session: str) -> None:
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", session):
        raise ValueError("invalid Colab session name")


def _clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if _clean(k) is not None}
    if isinstance(value, list):
        return [_clean(item) for item in value]
    if isinstance(value, str) and any(c in value for c in "/\\\r\n\x1b"):
        return None
    return value


def _exchange(session: str, seconds: int, job: dict[str, Any], data: bytes) -> dict[str, Any]:
    deadline = time.monotonic() + seconds
    tag = "imagen-" + uuid.uuid4().hex
    remote = "/content/" + tag
    allowed = (
        "PATH",
        "HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
        "LANG",
        "SYSTEMROOT",
        "DBUS_SESSION_BUS_ADDRESS",
    )
    env = {k: os.environ[k] for k in allowed if k in os.environ}

    def run(command: str, *args: str) -> None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        subprocess.run(
            ["colab", command, "-s", session, *args],
            env=env,
            check=True,
            timeout=remaining,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    pending: list[str] = []

    def cleanup() -> None:
        # Never trust a returned filename or extend the overall deadline.
        for suffix in pending:
            with suppress(OSError, subprocess.SubprocessError):
                run("rm", remote + suffix)

    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        stack.callback(cleanup)
        directory = Path(tmp)
        digest = ""
        if job:
            readonly = job["operation"] in _READ_ONLY
            raw = json.dumps(dict(job, size=len(data), readonly=readonly), allow_nan=False).encode()
            digest = hashlib.sha256(raw).hexdigest()
            for suffix, content in ((".request", raw), (".input", data)):
                local = directory / (tag + suffix)
                local.write_bytes(content)
                pending.append(suffix)
                run("upload", str(local), remote + suffix)
        script = directory / "worker.py"
        script.write_text(_SCRIPT.replace("TAG", tag).replace("DIGEST", digest))
        pending.append(".json")
        if job and not readonly:
            pending.append(".output")
        run("exec", "-f", str(script), "--timeout", str(seconds))
        if job:
            # A completed script already unlinked the uploads before dispatch.
            pending.remove(".request")
            pending.remove(".input")
        result = directory / "reply.json"
        run("download", remote + ".json", str(result))
        if result.stat().st_size > 1024 * 1024:
            raise ValueError
        reply = json.loads(result.read_bytes())
        if not isinstance(reply, dict) or reply.get("tag") != tag:
            raise ValueError
        if reply.get("status") == "failed":
            return {"status": "failed"}
        if reply.get("schema_version") != 1 or reply.get("status") not in _SUCCESS:
            raise ValueError
        if not job:
            return reply
        if not isinstance(reply.get("report"), dict):
            raise ValueError
        response = {"status": reply["status"], "report": _clean(reply["report"])}
        if job["operation"] not in _READ_ONLY:
            size = reply.get("size")
            if type(size) is not int or not 0 < size <= _LIMIT:
                raise ValueError
            output = directory / "output.bin"
            run("download", remote + ".output", str(output))
            if output.stat().st_size != size:
                raise ValueError
            produced = output.read_bytes()
            if hashlib.sha256(produced).hexdigest() != reply.get("output_sha256"):
                raise ValueError
            response["output_bytes"] = produced
        return response


def probe(session: str) -> dict[str, Any]:
    _session(session)
    try:
        reply = _exchange(session, 60, {}, b"")
        caps = reply.get("capabilities")
        if (
            reply["status"] != "succeeded"
            or type(reply.get("cuda")) is not bool
            or not isinstance(caps, dict)
            or not all(type(v) is bool for v in caps.values())
            or not re.fullmatch("[0-9a-f]{64}", reply.get("worker_digest", ""))
        ):
            raise ValueError
        return {
            "state_mode": "colab",
            "gpu": "cuda" if reply["cuda"] else "cpu",
            "gpu_vendor": "colab",
            "gpu_name": _clean(reply.get("gpu_name")) if reply["cuda"] else None,
            "gpu_vram_mb": reply.get("gpu_vram_mb") if reply["cuda"] else None,
            "worker_digest": reply["worker_digest"],
            "capabilities": _clean(caps),
            "imagen_cli_version": _clean(reply.get("imagen_cli_version")),
            "raiw_version": _clean(reply.get("raiw_version")),
            "max_attempts": 1,
        }
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, RecursionError):
        raise ValueError("Colab probe failed; check the session and installed worker") from None


def submit(session: str, submission: dict[str, Any], data: bytes) -> dict[str, Any]:
    _session(session)
    reject_client_paths(submission)
    operation = submission.get("operation")
    params = submission.get("params", {})
    seconds = submission.get("max_seconds")
    if (
        submission.get("schema_version") != 1
        or not isinstance(operation, str)
        or operation not in worker_cli.OPERATIONS
        or operation == "probe"
        or operation.endswith(".batch")
        or not isinstance(params, dict)
        or type(seconds) is not int
        or seconds < 1
    ):
        raise ValueError("invalid Colab image job")
    reject_client_paths(params)
    digest = hashlib.sha256(data).hexdigest()
    if not 0 < len(data) <= _LIMIT or digest != submission.get("input_sha256"):
        raise ValueError("invalid Colab input size or digest")
    job = {"schema_version": 1, "operation": operation, "params": params, "input_sha256": digest}
    if "required_gpu" in submission:
        job["required_gpu"] = submission["required_gpu"]
    try:
        return _exchange(session, seconds, job, data)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, RecursionError):
        # Persist a terminal result instead of leaving a retryable queued intent.
        return {"status": "unknown"}
