"""GPU controls on real command screens; no provider or worker calls."""

import asyncio
import io
from unittest.mock import Mock

import pytest
from PIL import Image
from textual.widgets import Input, Select
from textual.widgets._select import SelectOverlay

from imagen_cli.application import remote_service
from imagen_cli.application.container import Container
from imagen_cli.application.gpu import GPU_CHOICES
from imagen_cli.cli.tui.app import Deps, ResultScreen, WorkbenchApp

ART = "art_" + "a" * 32


@pytest.fixture
def app(tmp_path, monkeypatch):
    endpoints = {
        "lab": {"colab_session": "existing", "gpu_vram_mb": 15360},
        "cloud": {"gpu_vendor": "modal", "gpu_vram_mb": 81920},
        "pool": {"gpu_vendor": "salad"},
        "other": {},
    }
    monkeypatch.setattr(remote_service, "remotes", lambda: endpoints)
    with Container(workspace=str(tmp_path)) as container:
        execute = Mock(return_value=("succeeded", {}))
        yield WorkbenchApp(Deps(container.repositories, container.artifact_store, execute=execute))


async def submit(app, pilot):
    await pilot.press("ctrl+enter")
    async with asyncio.timeout(5):
        while not isinstance(app.screen, ResultScreen):
            await pilot.pause()
    await pilot.pause()
    app.deps.execute.assert_called_once()
    return app.deps.execute.call_args.args[1]


def test_gpu_options_follow_endpoint_and_reset_even_for_shared_models(app):
    async def run():
        async with app.run_test(size=(80, 24)) as pilot:
            app._open_command_form("watermark classify", {"artifact": ART})
            await pilot.pause()
            remote = app.screen.query_one("#remote", Select)
            gpu = app.screen.query_one("#remote_gpu", Select)
            assert not gpu.display and not app.screen.query_one("#label-remote_gpu").display
            for endpoint, vendor in (("lab", "colab"), ("cloud", "modal"), ("pool", "salad")):
                remote.value = endpoint
                await pilot.pause()
                assert gpu.display and gpu.region.height == 1 and gpu.value == Select.NULL
                gpu.focus()
                await pilot.press("enter")
                overlay = gpu.query_one(SelectOverlay)
                assert overlay.display and 0 <= overlay.region.y < overlay.region.bottom <= 24
                assert tuple(str(o.prompt) for o in overlay.options[1:]) == GPU_CHOICES[vendor]
                await pilot.press("down", "enter")
                assert gpu.value == GPU_CHOICES[vendor][0]
            for endpoint in ("other", ""):
                remote.value = endpoint
                await pilot.pause()
                assert not gpu.display and gpu.value == Select.NULL
            args = await submit(app, pilot)
            assert "remote_gpu" not in args and "remote" not in args

    asyncio.run(run())


@pytest.mark.parametrize("vendor", ["modal", "salad"])
def test_deploy_update_only_submits_current_vendors_gpu(app, vendor):
    async def run():
        async with app.run_test(size=(140, 40)) as pilot:
            app._open_command_form("deploy update", {"image": "example:offline"})
            await pilot.pause()
            form = app.screen
            provider = form.query_one("#vendor", Select)
            modal = form.query_one("#modal_gpu", Select)
            salad = form.query_one("#salad_gpu", Select)
            assert not modal.display and not salad.display
            await pilot.click("#vendor")
            assert provider.expanded
            await pilot.press("end", "enter")
            assert modal.display and not salad.display
            assert modal.region.height == 1 and modal.region.y > provider.region.y
            await pilot.click("#modal_gpu")
            assert modal.expanded
            await pilot.press("end", "enter")
            specification = form.query_one("#modal_gpu_custom", Input)
            assert specification.display
            specification.value = "H100:2"
            assert form.values()["modal_gpu"] == "H100:2"
            modal.value = "H100"
            provider.value = "salad"
            await pilot.pause()
            assert salad.display and not modal.display and modal.value == Select.NULL
            assert not specification.display and not specification.value
            salad.value = "RTX-4090"
            if vendor == "modal":
                provider.value = "modal"
                await pilot.pause()
                assert salad.value == Select.NULL
                modal.value = "A100-80GB"
            args = await submit(app, pilot)
            assert {k: v for k, v in args.items() if k.endswith("_gpu")} == {
                vendor + "_gpu": "A100-80GB" if vendor == "modal" else "RTX-4090"
            }

    asyncio.run(run())


@pytest.mark.parametrize("endpoint", ["", "cloud", "other"])
def test_optional_gpu_no_low_vram_warning_for_local_sufficient_or_unknown(app, endpoint):
    async def run():
        async with app.run_test(notifications=True) as pilot:
            app._open_command_form(
                "watermark all", {"artifact": ART, "pipeline": "qwen-zimage", "remote": endpoint}
            )
            await pilot.pause()
            args = await submit(app, pilot)
            assert args.get("remote", "") == endpoint and "remote_gpu" not in args
            assert not app.screen.query("Toast.-warning")

    asyncio.run(run())


@pytest.mark.parametrize(
    ("lang", "pipeline", "word"),
    [
        ("en", "qwen-zimage", "exceeds"),
        ("zh-CN", "qwen21-zimage", "显存"),
    ],
)
def test_qwen_warning_precedes_dispatch_without_approval_or_blocking(
    app, monkeypatch, lang, pipeline, word
):
    monkeypatch.setenv("IMAGEN_LANG", lang)
    image = io.BytesIO()
    Image.new("RGB", (1024, 512)).save(image, "PNG")
    app.deps.store.stage(ART, image.getvalue())
    app.deps.store.publish(ART)
    notify = Mock(wraps=app.notify)
    monkeypatch.setattr(app, "notify", notify)
    events = Mock()
    events.attach_mock(notify, "notify")
    events.attach_mock(app.deps.execute, "execute")

    async def run():
        async with app.run_test(size=(100, 30), notifications=True) as pilot:
            app._open_command_form(
                "watermark invisible",
                {
                    "remote": "lab",
                    "artifact": ART,
                    "pipeline": pipeline,
                    "tile": "true",
                },
            )
            await pilot.pause()
            form = app.screen
            form.query_one("#remote_gpu", Select).value = "T4"
            assert not form.query_one("#accept_remote", Input).value
            args = await submit(app, pilot)
            assert args["remote_gpu"] == "T4" and args["remote"] == "lab"
            assert "accept_remote" not in args and not args["accept_license"]
            assert [call[0] for call in events.mock_calls] == ["notify", "execute"]
            toast = app.screen.query_one("Toast.-warning")
            text = toast.render().plain
            assert word in text and pipeline in text and "80.03 GiB" in text
            assert "15.00 GiB" in text and toast.region.bottom <= 30

    asyncio.run(run())
