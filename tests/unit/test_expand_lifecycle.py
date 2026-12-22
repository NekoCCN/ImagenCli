"""Offline endpoint ownership, replay and close across CLI invocations."""

import io
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from PIL import Image

from imagen_cli.application import remote_service as remote
from imagen_cli.application.container import Container
from imagen_cli.application.session_service import SessionService

URL = "https://worker.example"
REF = "env:WORKER_TEST_TOKEN"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(remote.i18n, "config_path", lambda: tmp_path / "config.json")
    monkeypatch.setenv("WORKER_TEST_TOKEN", "fake-secret")
    monkeypatch.setattr(
        remote,
        "TRANSPORT",
        httpx.MockTransport(lambda request: pytest.fail(f"Unexpected request: {request.method}")),
    )
    probes = []

    def probe(record, private_store=None):
        probes.append(record["endpoint"])
        return {
            "gpu_vendor": "salad" if record.get("gateway_credential_ref") else "modal",
            "worker_digest": "sha256:fake",
            "gpu": "T4",
            "state_mode": "queue",
        }

    monkeypatch.setattr(remote, "_meta", probe)
    return probes


def register(vendor):
    if vendor == "colab":
        return remote.add_colab("node", "notebook")
    return remote.add("node", URL, REF, gateway_credential_ref=REF if vendor == "salad" else None)


@pytest.mark.parametrize("vendor", ["modal", "salad", "colab"])
def test_same_endpoint_reuses_persisted_registration_without_contact(vendor, isolated):
    first = register(vendor)
    original = remote.i18n.config_path().read_bytes()
    second = register(vendor)
    assert isolated == [first["endpoint"]]
    assert second["reused"] and second["gpu_vendor"] == vendor
    assert remote.i18n.config_path().read_bytes() == original
    assert b"fake-secret" not in original
    with pytest.raises(ValueError, match="node"):
        if vendor == "colab":
            remote.add_colab("alias", "notebook")
        else:
            remote.add("alias", "https://WORKER.example:443/", REF)
    assert list(remote.remotes()) == ["node"]


def test_conflicting_target_or_credentials_cannot_overwrite_registration(isolated):
    register("modal")
    with pytest.raises(ValueError, match="node"):
        remote.add("node", "https://another.example", REF)
    with pytest.raises(ValueError, match="node"):
        register("salad")
    assert isolated == [URL]
    assert remote.get("node")["endpoint"] == URL


def test_concurrent_registration_has_one_owner(isolated):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(register, ["modal", "modal"]))
    assert sorted(row["reused"] for row in results) == [False, True]
    assert isolated == [URL]


@pytest.fixture
def source(tmp_path):
    workspace = str(tmp_path / "workspace")
    with Container(workspace=workspace) as container:
        service = SessionService(container.repositories, container.artifact_store)
        session = service.create_session("offline")
        turn = service.create_turn(
            session.id,
            instruction="source",
            operation="generate",
            resolved_profile_snapshot={},
            model="fake",
            parameters={},
        )
        image = io.BytesIO()
        Image.new("RGB", (16, 16)).save(image, format="PNG")
        artifact = service.save_artifact(turn.id, image.getvalue(), origin_manifest={})
    return workspace, artifact.id


def run(source, digest=None):
    workspace, artifact = source
    with Container(workspace=workspace) as container:
        return remote.run_operation(
            container.repositories,
            container.artifact_store,
            artifact,
            "node",
            "watermark.identify",
            accept_remote=digest,
        )


def test_duplicate_during_upload_and_after_restart_never_posts_twice(source, monkeypatch):
    register("modal")
    digest = run(source)[1]["job_digest"]
    posts = []

    def worker(request):
        posts.append(request.method)
        assert len(posts) == 1
        assert run(source, digest)[1]["replayed"]
        return httpx.Response(200, json={"status": "succeeded", "report": {"found": True}})

    monkeypatch.setattr(remote, "TRANSPORT", httpx.MockTransport(worker))
    first = run(source, digest)[1]
    status, replay = run(source, digest)
    assert status == "succeeded" and replay["report"] == {"found": True}
    assert replay["remote_job"] == first["remote_job"] and replay["replayed"]
    assert posts == ["POST"]


@pytest.mark.parametrize("accepted", [True, False])
def test_lost_response_preserves_intent_and_any_worker_id(source, monkeypatch, accepted):
    register("salad")
    digest = run(source)[1]["job_digest"]
    posts = []

    def worker(request):
        if request.method == "POST":
            posts.append(request.method)
            if accepted:
                return httpx.Response(202, json={"job_id": "worker-id"})
        raise httpx.ReadTimeout("lost", request=request)

    monkeypatch.setattr(remote, "TRANSPORT", httpx.MockTransport(worker))
    with pytest.raises(remote.RemoteError, match="submitted|connection"):
        run(source, digest)
    status, replay = run(source, digest)
    assert status == "unknown" and replay["replayed"]
    with Container(workspace=source[0]) as container:
        (row,) = remote.jobs_list(container.repositories)
        assert row["provider_job_id"] == ("worker-id" if accepted else None)
        assert row["id"] == replay["remote_job"] and row["status"] == "unknown"
        if not accepted:
            with pytest.raises(ValueError, match="unknown|unconfirmed"):
                remote.job_cancel(container.repositories, row["id"])
    assert posts == ["POST"]


@pytest.mark.parametrize("state", ["queued", "running", "unknown"])
def test_active_or_uncertain_work_blocks_both_close_and_remove(source, monkeypatch, state):
    from imagen_cli.application import remote_lifecycle as life

    register("colab")
    monkeypatch.setattr(remote, "_submit", lambda *a, **kw: {"status": state})
    job = run(source, run(source)[1]["job_digest"])[1]["remote_job"]
    with Container(workspace=source[0]) as container:
        repos = container.repositories
        info = life.inspect_endpoint(repos, "node")
        assert info["active_jobs"] == [job] and not info["can_close"]
        assert [row["id"] for row in life.active_jobs(repos, "node")] == [job]
        with pytest.raises(ValueError, match=job):
            life.close(repos, "node", confirm=True)
        with pytest.raises(ValueError, match=job):
            remote.remove("node", repositories=repos)
        assert container.execute("remote colab", {"name": "node", "session": "notebook"})[1][
            "reused"
        ]
        status, data = container.execute("remote colab", {"name": "node", "session": "replacement"})
        assert status == "validation_error" and job in data["error"]["detail"]
    assert remote.get("node")["colab_session"] == "notebook"


@pytest.mark.parametrize("vendor", ["modal", "salad", "colab"])
def test_close_requires_explicit_confirmation_only_forgets_local_registration(
    tmp_path: Path,
    vendor,
    isolated,
):
    from imagen_cli.application import remote_lifecycle as life

    remote.i18n.config_path().write_text('{"language":"zh-CN"}', encoding="utf-8")
    register(vendor)
    remote.add_colab("other", "other-session")
    with Container(workspace=str(tmp_path / "workspace")) as container:
        repos = container.repositories
        with pytest.raises(ValueError, match="confirm"):
            life.close(repos, "node")
        info = life.inspect_endpoint(repos, "node")
        assert info["ownership"] == "external" and info["can_close"]
        assert life.close(repos, "node", confirm=True) == {
            "closed": "node",
            "scope": "local",
            "ownership": "external",
            "resource_deleted": False,
        }
    assert list(remote.remotes()) == ["other"]
    assert remote._config()["language"] == "zh-CN" and len(isolated) == 2
