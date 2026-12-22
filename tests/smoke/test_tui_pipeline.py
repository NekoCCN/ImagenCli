"""Compose a pipeline in the workbench and verify the actual file, not just the list."""

import asyncio

import pytest
from PIL import Image

pytest.importorskip("textual")

from textual.widgets import Input, Select  # noqa: E402

from imagen_cli.application.container import Container  # noqa: E402
from imagen_cli.cli.tui.app import Deps, ResultScreen, TransformScreen, WorkbenchApp  # noqa: E402
from tests.smoke.test_tui import until  # noqa: E402


def test_mixed_pipeline_confirms_each_model_without_changing_draft(tmp_path):
    from imagen_cli.cli.tui.app import LocalModelScreen

    source = tmp_path / "input.png"
    Image.new("RGB", (8, 6)).save(source)
    executed = []

    async def run():
        with Container(workspace=str(tmp_path / "ws")) as container:
            deps = Deps(container.repositories, container.artifact_store)
            app = WorkbenchApp(deps)
            async with app.run_test(size=(80, 24)) as pilot:
                studio = TransformScreen(deps, None, None, source, destination=tmp_path / "out.png")
                studio._run_pipeline = executed.append
                await app.push_screen(studio)
                await pilot.press("l")
                editor = app.screen
                for group, op in [
                    ("ops", "invert"),
                    ("models", "superres"),
                    ("models", "matte"),
                    ("models", "superres"),
                    ("ops", "rotate"),
                ]:
                    editor.query_one("#pipe-kind", Select).value = group
                    await pilot.pause()
                    editor.source.value = op
                    await pilot.press("a")
                await pilot.press("ctrl+enter")
                await until(pilot, lambda: app.screen is studio)
                draft = studio.pipelines[studio.CUSTOM]
                assert [s["op"] for s in draft] == [
                    "invert",
                    "superres",
                    "matte",
                    "superres",
                    "rotate",
                ]
                await pilot.press("enter")
                await until(pilot, lambda: isinstance(app.screen, LocalModelScreen))
                app.screen.dismiss("realesrgan-x4plus")
                await until(pilot, lambda: getattr(app.screen, "family", "") == "matting")
                assert all(row.get("backend") != "api:replicate" for row in app.screen.rows)
                await pilot.press("escape")
                assert not executed
                await pilot.press("enter")
                for family, model in [
                    ("superres", "realesrgan-x4plus"),
                    ("matting", "birefnet-lite"),
                    ("superres", "realesrgan-x4plus-anime"),
                ]:
                    await until(
                        pilot, lambda family=family: getattr(app.screen, "family", "") == family
                    )
                    app.screen.dismiss(model)
                    await pilot.pause()
                assert len(executed) == 1
                assert [s["params"]["model"] for s in executed[0][1:4]] == [
                    "realesrgan-x4plus",
                    "birefnet-lite",
                    "realesrgan-x4plus-anime",
                ]
                assert all("accept" not in s["params"] for s in draft)
                assert executed[0][0] == draft[0] and executed[0][-1] == draft[-1]

    asyncio.run(run())


def test_pipeline_order_parameters_cancel_and_file_output(tmp_path):
    source, target = tmp_path / "in.png", tmp_path / "out.png"
    Image.new("RGB", (12, 8), (60, 80, 100)).save(source)

    async def run():
        with Container(workspace=str(tmp_path / "ws")) as container:
            deps = Deps(container.repositories, container.artifact_store)
            app = WorkbenchApp(deps)
            async with app.run_test(size=(80, 24)) as pilot:
                screen = TransformScreen(deps, None, None, source, destination=target)
                await app.push_screen(screen)
                await pilot.wait_for_scheduled_animations()
                assert await pilot.click("#transform-pipeline")
                await until(pilot, lambda: bool(app.screen.query("#pipe-source")))
                editor = app.screen
                selector = editor.query_one("#pipe-source", Select)
                for op in ("invert", "brightness"):
                    selector.value = op
                    await pilot.press("a")
                await pilot.press("p")
                await until(pilot, lambda: bool(app.screen.query("#f_0_factor")))
                app.screen.query_one("#f_0_factor", Input).value = "0.5"
                await pilot.press("ctrl+enter")
                await until(pilot, lambda: app.screen is editor)
                assert await pilot.click("#pipe-up")
                await pilot.press("a", "delete")
                await pilot.wait_for_scheduled_animations()
                assert await pilot.click("#pipe-use")
                await until(pilot, lambda: app.screen is screen)
                assert not target.exists()
                await pilot.press("l", "delete", "escape")
                assert app.screen is screen
                await pilot.press("enter")
                await until(pilot, lambda: isinstance(app.screen, ResultScreen))
                with Image.open(target) as output:
                    assert output.convert("RGB").getpixel((0, 0)) == (225, 215, 205)
                assert not app._session_rows()

    asyncio.run(run())


def test_recipe_rgb_edits_do_not_change_next_copy():
    from textual.app import App

    from imagen_cli.cli.tui.pipeline import PipelineScreen

    async def run():
        app = App()
        async with app.run_test(size=(120, 36)) as pilot:
            editor = PipelineScreen([])
            await app.push_screen(editor)
            editor.query_one("#pipe-kind", Select).value = "recipes"
            await pilot.pause()
            editor.source.value = "橙青影视色彩平衡 (Teal & Orange)"
            await pilot.press("a", "up", "up", "p")
            await until(pilot, lambda: bool(app.screen.query("#f_0_shadows")))
            app.screen.query_one("#f_0_shadows", Input).value = "0.25,0,-0.2"
            await pilot.press("ctrl+enter", "a")
            assert editor.steps[0]["params"]["shadows"] == [0.25, 0, -0.2]
            assert editor.steps[3]["params"]["shadows"] == [-0.15, -0.05, 0.2]

    asyncio.run(run())
