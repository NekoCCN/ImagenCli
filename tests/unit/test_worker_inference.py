"""Remote inference uses local pixels and server-owned paths."""

import base64
import io
from pathlib import Path

import pytest
from PIL import Image

from imagen_cli.application import superres
from imagen_cli.remote import worker_cli

pytest.importorskip("fastapi")
from test_worker_app import AUTH, build, job, post, wait_for  # noqa: E402

MP4 = b"\x00\x00\x00\x18ftypisom" + bytes(12)


@pytest.mark.parametrize("operation", ["superres", "watermark.resample"])
def test_image_inference_uses_local_pixels_without_download(tmp_path, monkeypatch, operation):
    source = Image.frombytes("LA", (6, 4), bytes(range(48)))
    data = io.BytesIO()
    resample = operation == "watermark.resample"
    source.save(data, format="PNG", icc_profile=b"profile" if resample else None)
    params = {"model": "realesrgan-x2plus", "backend": "cpu", "tile": 8, "overlap": 0}
    expected = source.convert("RGBA")
    if operation == "watermark.resample":
        params["factor"] = 0.75
        expected = source.convert("RGBA").resize((4, 3), Image.Resampling.LANCZOS)

    def upscale(image, *, model, backend, tile, overlap, accept, **kwargs):
        assert (model, backend, tile, overlap, accept) == ("realesrgan-x2plus", "cpu", 8, 0, False)
        return image.resize((image.width * 2, image.height * 2)), {"provider": "cpu"}

    monkeypatch.setattr(superres, "upscale", upscale)
    response = post(build(tmp_path), job(operation=operation, params=params), data.getvalue())
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "succeeded", result
    assert result["report"]["engine"]["provider"] == "cpu"
    if operation == "watermark.resample":
        assert result["report"]["verified"] is False
        assert result["report"]["plan"]["intermediate_size"] == [4, 3]
    with Image.open(io.BytesIO(base64.b64decode(result["output"]["base64"]))) as image:
        if resample:
            assert image.info["icc_profile"] == b"profile"
        else:
            assert image.info["icc_profile"][36:40] == b"acsp"
        assert image.mode == ("LA" if resample else "RGBA")
        assert image.size == (expected.width * 2, expected.height * 2)
        assert image.tobytes() == expected.resize(image.size).convert(image.mode).tobytes()


def test_inference_probe_needs_installed_weights(tmp_path, monkeypatch):
    monkeypatch.setattr(superres, "available_providers", lambda: ["CPUExecutionProvider"])
    monkeypatch.setattr(superres, "weights_path", lambda model: tmp_path / model)
    client = build(tmp_path)
    meta = client.get("/v1/meta", headers=AUTH).json()
    assert {"superres", "watermark.resample"} <= set(meta["operations"])
    assert not meta["capabilities"]["superres"]
    assert not meta["capabilities"]["resample"]
    (tmp_path / "realesrgan-x2plus").write_bytes(b"mock")
    assert client.get("/v1/meta", headers=AUTH).json()["capabilities"]["superres"]


@pytest.mark.parametrize("name", ["identify", "metadata", "visible", "all", "invisible"])
def test_video_is_async_with_container_and_read_only_contract(tmp_path, monkeypatch, name):
    operation = "watermark.video." + name
    payload = job(operation=operation, media_type="video/mp4")
    denied = post(build(tmp_path), payload, MP4)
    assert denied.status_code == 422 and denied.json()["detail"] == "sync_unsupported"

    def handle(request):
        assert request["operation"] == operation
        assert Path(request["input"]).suffix == ".mp4"
        if name == "identify":
            assert request["output"] is None
        else:
            Path(request["output"]).write_bytes(MP4)
        return {"status": "succeeded", "report": {"name": name}}

    monkeypatch.setattr(worker_cli, "handle", handle)
    client = build(tmp_path, mode="queue")
    response = post(client, payload, MP4)
    assert response.status_code == 202, response.text
    record = wait_for(client, response.json()["job_id"])
    assert record["status"] == "succeeded", record
    assert record["report"]["name"] == name
    if name == "identify":
        assert "output" not in record
    else:
        assert record["output"]["media_type"] == "video/mp4"
        output = client.get(f"/v1/jobs/{record['job_id']}/output", headers=AUTH)
        assert output.headers["content-type"] == "video/mp4"
        assert output.content == MP4


@pytest.mark.parametrize("operation,params", [
    ("superres", {"accept": True}),
    ("watermark.resample", {"output_path": "/tmp/out"}),
    ("watermark.video.invisible", {"model": "../model"}),
    ("watermark.video.visible", {"mark": "/etc/file"}),
])
def test_http_inference_rejects_client_paths_and_downloads(tmp_path, operation, params):
    client = build(tmp_path, mode="queue")
    assert post(client, job(operation=operation, params=params), MP4).status_code == 422


def test_missing_video_output_fails_without_publishing(tmp_path, monkeypatch):
    monkeypatch.setattr(worker_cli, "handle", lambda request: {"status": "succeeded"})
    client = build(tmp_path, mode="shared-volume")
    response = post(client, job(operation="watermark.video.metadata"), MP4)
    record = wait_for(client, response.json()["job_id"])
    assert record["status"] == "failed"
    assert "output" not in record


def test_cli_rejects_download_consent_even_without_http(tmp_path, monkeypatch):
    source = tmp_path / "image.png"
    Image.new("RGB", (2, 2)).save(source)
    monkeypatch.setattr(superres, "upscale", lambda image, **kwargs: pytest.fail("ran model"))
    result = worker_cli.handle({
        "schema_version": 1, "operation": "superres", "input": str(source),
        "output": str(tmp_path / "result.png"), "params": {"accept": True},
    })
    assert result["status"] == "failed"
    assert "output" not in result
