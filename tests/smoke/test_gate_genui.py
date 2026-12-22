"""Exercise the local generative pipeline without loading weights."""

import asyncio
from pathlib import Path

import pytest
from PIL import Image

from imagen_cli.application import media_ops, operator_catalog
from imagen_cli.application.container import Container

pytest.importorskip("textual")

from textual.widgets import Input, Select  # noqa: E402

from imagen_cli.cli.tui.app import (  # noqa: E402
    ConfirmScreen,
    Deps,
    FilePickerScreen,
    ParamEditScreen,
    TransformScreen,
    WorkbenchApp,
)
from imagen_cli.cli.tui.pipeline import PipelineScreen  # noqa: E402
from tests.smoke.test_tui import until  # noqa: E402


def test_preview_uses_actual_pipeline_dimensions(tmp_path):
    from imagen_cli.cli.tui.pipeline import preview_size

    steps = [
        {"op": "crop", "params": {"left": 8, "top": 4}},
        {"op": "linear_resize", "params": {"width": 48}},
        {"op": "generative", "params": {"mode": "upscale", "model_dir": str(tmp_path)}},
    ]
    assert preview_size((104, 68), steps) == (96, 64)


@pytest.fixture(autouse=True)
def local_catalog(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert operator_catalog.get_operator_item("generative") is not None
    assert "generative" in media_ops.OPS


@pytest.mark.parametrize(("lang", "size"), [("zh-CN", (80, 24)), ("en", (140, 40))])
def test_select_model_and_mask_then_cancel_or_consent(tmp_path, monkeypatch, lang, size):
    monkeypatch.setenv("IMAGEN_LANG", lang)
    model = tmp_path / "sd [local]"
    model.mkdir()
    mask = tmp_path / "mask.png"
    Image.new("L", (96, 64), 255).save(mask)
    source = tmp_path / "input.png"
    Image.new("RGB", (96, 64)).save(source)
    executed = []

    async def run():
        with Container(workspace=str(tmp_path / "ws")) as container:
            deps = Deps(container.repositories, container.artifact_store)
            app = WorkbenchApp(deps)
            async with app.run_test(size=size) as pilot:
                studio = TransformScreen(deps, None, None, source, destination=tmp_path / "out.png")
                monkeypatch.setattr(studio, "_run_pipeline", executed.append)
                await app.push_screen(studio)
                await pilot.press("m")
                await until(pilot, lambda: isinstance(app.screen, PipelineScreen))
                composer = app.screen
                assert await pilot.click("#pipe-source SelectCurrent")
                await pilot.press("end", "enter")
                assert composer.source.value == "generative"
                await pilot.press("a", "p")
                await until(pilot, lambda: isinstance(app.screen, ParamEditScreen))
                form = app.screen
                assert not form.query("#f_0_accept")
                assert await pilot.click("#f_0_mode SelectCurrent")
                await pilot.press("home", "down", "enter")
                assert form.query_one("#f_0_mode", Select).value == "inpaint"
                directory = form.query_one("#f_0_model_dir", Input)
                directory.focus()
                await pilot.press("f4")
                await until(pilot, lambda: isinstance(app.screen, FilePickerScreen))
                assert app.screen.mode == "directory"
                app.screen.query_one("#picker-path", Input).value = str(model)
                app.screen.query_one("#picker-path", Input).focus()
                await pilot.press("enter")
                assert await pilot.click("#picker-confirm")
                await until(pilot, lambda: directory.value == str(model))
                await pilot.press("ctrl+enter")
                assert app.screen is form  # inpaint requires a mask
                assert await pilot.click("#guide-f_0_mask")
                await until(pilot, lambda: isinstance(app.screen, FilePickerScreen))
                assert app.screen.mode == "open"
                search = app.screen.query_one("#picker-search", Input)
                search.value = mask.name
                search.focus()
                await pilot.press("enter")
                await until(pilot, lambda: app.screen is form)
                form.query_one("#f_0_prompt", Input).value = "clouds [soft]"
                await pilot.press("ctrl+enter")
                await until(pilot, lambda: app.screen is composer)
                await pilot.press("ctrl+enter")
                await until(pilot, lambda: app.screen is studio)
                draft = studio.pipelines[studio.CUSTOM][0]["params"]
                assert draft["model_dir"] == str(model) and draft["mask"] == str(mask)
                assert draft["prompt"] == "clouds [soft]"
                assert "96×64" in str(studio.status.render())
                assert studio.status.region.bottom <= studio.query_one(".dialog-actions").region.y
                await pilot.press("enter")
                await until(pilot, lambda: isinstance(app.screen, ConfirmScreen))
                assert str(model) in app.screen.prompt
                assert app.screen.focused.id == "confirm-no"
                await pilot.press("escape")
                await until(pilot, lambda: app.screen is studio)
                assert not executed and "accept" not in draft
                await pilot.press("enter")
                await until(pilot, lambda: isinstance(app.screen, ConfirmScreen))
                assert await pilot.click("#confirm-yes")
                await until(pilot, lambda: app.screen is studio)
                assert executed == [[{"op": "generative", "params": {**draft, "accept": True}}]]
                assert "accept" not in draft
                await pilot.press("enter", "enter")
                assert len(executed) == 1 and app.screen is studio

    asyncio.run(run())


def test_mixed_geometry_and_cancel_second_license(tmp_path: Path, monkeypatch):
    source = tmp_path / "input.png"
    Image.new("RGB", (96, 64)).save(source)
    executed = []

    async def run():
        with Container(workspace=str(tmp_path / "ws")) as container:
            deps = Deps(container.repositories, container.artifact_store)
            app = WorkbenchApp(deps)
            async with app.run_test(size=(100, 30)) as pilot:
                studio = TransformScreen(deps, None, None, source, destination=tmp_path / "out.png")
                monkeypatch.setattr(studio, "_run_pipeline", executed.append)
                await app.push_screen(studio)
                params = {"model_dir": str(tmp_path), "mode": "outpaint", "left": 16, "top": 8}
                draft = [
                    {"op": "generative", "params": params},
                    {"op": "rotate", "params": {"degrees": 90}},
                    {"op": "generative", "params": {"model_dir": str(tmp_path), "mode": "upscale"}},
                ]
                studio.pipelines[studio.CUSTOM] = draft
                await pilot.press("l", "ctrl+enter")
                await until(pilot, lambda: app.screen is studio)
                assert "144×224" in str(studio.status.render())
                await pilot.press("enter", "y")
                await until(pilot, lambda: isinstance(app.screen, ConfirmScreen))
                assert "3/3" in app.screen.prompt
                assert await pilot.click("#confirm-no")
                await until(pilot, lambda: app.screen is studio)
                assert not executed and all("accept" not in step["params"] for step in draft)

    asyncio.run(run())


def test_instructir_task_and_one_run_consent(tmp_path, monkeypatch):
    source = tmp_path / "input.png"
    Image.new("RGB", (96, 64)).save(source)
    executed = []

    async def run():
        with Container(workspace=str(tmp_path / "ws")) as container:
            deps = Deps(container.repositories, container.artifact_store)
            app = WorkbenchApp(deps)
            async with app.run_test(size=(80, 24)) as pilot:
                studio = TransformScreen(deps, None, None, source, destination=tmp_path / "out.png")
                monkeypatch.setattr(studio, "_run_pipeline", executed.append)
                await app.push_screen(studio)
                await pilot.press("m")
                await until(pilot, lambda: isinstance(app.screen, PipelineScreen))
                app.screen.source.value = "instructir"
                await pilot.press("a", "p")
                await until(pilot, lambda: isinstance(app.screen, ParamEditScreen))
                app.screen.query_one("#f_0_model_dir", Input).value = str(tmp_path)
                app.screen.query_one("#f_0_task", Select).value = "derain"
                await pilot.press("ctrl+enter", "ctrl+enter", "enter")
                await until(pilot, lambda: isinstance(app.screen, ConfirmScreen))
                assert "InstructIR" in app.screen.prompt and "derain" in app.screen.prompt
                assert await pilot.click("#confirm-yes")
                await until(pilot, lambda: bool(executed))
                assert executed[0][0]["params"] == {
                    "task": "derain",
                    "model_dir": str(tmp_path),
                    "accept": True,
                }
                assert "accept" not in studio.pipelines[studio.CUSTOM][0]["params"]

    asyncio.run(run())
