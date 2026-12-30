"""Local export through the workbench and its real workspace worker."""

import asyncio
import shutil

import pytest
from PIL import Image

from imagen_cli import i18n
from imagen_cli.application.container import Container
from imagen_cli.cli.registry import discover

pytest.importorskip("textual")

from textual.widgets import Button, Input, Select, Static  # noqa: E402

from imagen_cli.cli.tui.app import Deps, ResultScreen, WorkbenchApp  # noqa: E402
from tests.smoke.test_tui import until  # noqa: E402


@pytest.fixture
def app(tmp_path):
    with Container(workspace=str(tmp_path / "work")) as container:
        yield WorkbenchApp(
            Deps(
                container.repositories,
                container.artifact_store,
                execute=container.execute,
                workspace_root=container.resolved_workspace.root,
            )
        )


@pytest.mark.parametrize("size", [(80, 24), (100, 30), (140, 40)])
@pytest.mark.parametrize("language", ["en", "zh-CN"])
def test_file_first_import(app, tmp_path, monkeypatch, size, language):
    from pathlib import Path

    from imagen_cli.cli.tui.app import FilePickerScreen

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    source = tmp_path / "outside.png"
    target = tmp_path / "outside.jpg"
    Image.new("RGB", (24, 16), "red").save(source)
    original = source.read_bytes()

    async def run():
        async with app.run_test(size=size) as pilot:
            await pilot.press("i")
            await until(pilot, lambda: isinstance(app.screen, FilePickerScreen))
            picker = app.screen
            picker.table.move_cursor(row=picker.entries().index(source))
            await pilot.press("enter")
            await until(pilot, lambda: bool(app.screen.query("#more-convert")))
            await pilot.wait_for_scheduled_animations()
            assert await pilot.click("#more-convert")
            await until(pilot, lambda: bool(app.screen.query("#location-local")))
            assert app.screen.query_one("#location-library", Button).disabled
            await until(pilot, lambda: app.screen.query_one("#location-local").region.height == 1)
            await pilot.press("enter")
            await until(pilot, lambda: bool(app.screen.query("#image-export")))
            assert app.screen.field_value("source") == "file"
            assert app.screen.field_value("file") == str(source)
            app.screen.query_one("#to", Input).value = str(target)
            await pilot.press("ctrl+enter")
            await until(pilot, lambda: isinstance(app.screen, ResultScreen))
            assert app.screen.status == "succeeded"
            with Image.open(target) as result:
                assert result.format == "JPEG" and result.size == (24, 16)
            assert source.read_bytes() == original
            assert not app._session_rows()
            assert not app.deps.repositories.list("artifacts")

    token = i18n.set_language(language)
    try:
        asyncio.run(run())
    finally:
        i18n.reset_language(token)


@pytest.mark.parametrize("library_input", [False, True])
@pytest.mark.parametrize("library_output", [False, True])
def test_export_locations(app, tmp_path, library_input, library_output):
    local, stored, target = (tmp_path / name for name in ("local.png", "stored.png", "out.png"))
    Image.new("RGB", (18, 12), "red").save(local)
    Image.new("RGB", (30, 20), "green").save(stored)
    session = "ses_" + "1" * 32
    app.deps.repositories.insert(
        "sessions",
        {
            "id": session,
            "name": "media",
            "version": 1,
            "created_at": "2026-10-24T00:00:00Z",
        },
    )
    assert app.deps.import_image(session, str(stored))[0] == "succeeded"

    async def run():
        async with app.run_test(size=(80, 24)) as pilot:
            await until(pilot, lambda: app.current == session)
            app.action_image_export()
            for library in (library_input, library_output):
                await pilot.wait_for_scheduled_animations()
                assert not app.screen.query_one("#location-library", Button).disabled
                if library:
                    await pilot.press("right", "enter")
                else:
                    assert await pilot.click("#location-local")
            await until(pilot, lambda: bool(app.screen.query("#image-export")))
            form = app.screen
            if library_input:
                assert form.field_value("artifact") == app._current_artifact()[0]
            else:
                form.query_one("#file", Input).value = str(local)
            if library_output:
                assert not form.query("#to")
                form.query_one("#format", Select).value = "png"
            else:
                form.query_one("#to", Input).value = str(target)
            form.query_one("#resize", Select).value = "percent"
            form.query_one("#percent", Input).value = "50"
            await pilot.press("ctrl+enter")
            await until(pilot, lambda: isinstance(app.screen, ResultScreen))
            assert app.screen.status == "succeeded", app.screen.data
            assert app.screen.data["stored"] is library_output
            assert len(app._load_artifacts(session)) == 1 + int(library_output)
            if library_output:
                assert not target.exists()
                result = app.deps.store.get(app.screen.data["artifact"]["id"])
            else:
                result = target
            with Image.open(result) as image:
                assert image.size == ((15, 10) if library_input else (9, 6))
            assert not (tmp_path / "local.imagen.png").exists()

    asyncio.run(run())


@pytest.mark.parametrize(
    "library_input,library_output", [(False, False), (False, True), (True, False)]
)
def test_transform_studio_locations(app, tmp_path, library_input, library_output):
    from imagen_cli.cli.tui.app import FilePickerScreen, TransformScreen

    source = tmp_path / "source.png"
    target = tmp_path / "result.png"
    Image.new("RGB", (48, 32), "blue").save(source)
    session = "ses_" + "2" * 32
    if library_input or library_output:
        app.deps.repositories.insert(
            "sessions",
            {
                "id": session,
                "name": "studio",
                "version": 1,
                "created_at": "2026-10-24T00:00:00Z",
            },
        )
    if library_input:
        assert app.deps.import_image(session, str(source))[0] == "succeeded"

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press("t", "2" if library_input else "1")
            if not library_input:
                await until(pilot, lambda: isinstance(app.screen, FilePickerScreen))
                await app.screen.dismiss(source)
            await until(pilot, lambda: bool(app.screen.query("#location-options")))
            await pilot.press("2" if library_output else "1")
            if not library_output:
                await until(pilot, lambda: isinstance(app.screen, FilePickerScreen))
                await app.screen.dismiss(target)
            await until(pilot, lambda: isinstance(app.screen, TransformScreen))
            studio = app.screen
            await pilot.press("enter")
            await app.workers.wait_for_complete()
            assert app.screen is not studio, str(studio.status.render())
            assert len(app._load_artifacts(session)) == int(library_input) + int(library_output)
            assert not (tmp_path / "source.imagen.png").exists()
            result = app._load_artifacts(session)[0]["path"] if library_output else target
            with Image.open(result) as image:
                assert image.size == (48, 32)

    asyncio.run(run())


async def choose_local(app, pilot):
    for output in (False, True):
        await until(
            pilot,
            lambda output=output: (
                getattr(app.screen, "output", None) is output
                and app.screen.is_mounted
                and app.focused is app.screen.query_one("#location-local")
            ),
        )
        await pilot.press("1")
    await until(pilot, lambda: app.screen.is_mounted and bool(app.screen.query("#file")))


def test_guided_export_search_cancel_save_and_resize(app, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "test [red].png"
    Image.new("RGB", (40, 24), "red").save(source)

    async def run():
        async with app.run_test(size=(80, 24)) as pilot:
            app.action_image_export()
            await choose_local(app, pilot)
            form = app.screen
            await pilot.wait_for_scheduled_animations()
            assert await pilot.click("#guide-file")
            await until(pilot, lambda: app.screen is not form and app.screen.is_mounted)
            assert await pilot.click("#picker-search")
            await until(pilot, lambda: app.focused is app.screen.query_one("#picker-search"))
            await pilot.press("r", "e", "d", "enter")
            await until(pilot, lambda: app.screen is form and bool(form.field_value("file")))
            assert form.field_value("file") == str(source)
            form.query_one("#file").focus()
            await until(pilot, lambda: app.focused is form.query_one("#file"))
            await pilot.press("f4")
            await until(pilot, lambda: app.screen is not form and app.screen.is_mounted)
            await pilot.press("escape")
            await until(pilot, lambda: app.screen is form)
            assert app.screen is form and form.field_value("file") == str(source)
            assert await pilot.click("#guide-to")
            await until(pilot, lambda: app.screen is not form and app.screen.is_mounted)
            name = app.screen.query_one("#picker-name", Input)
            name.value = "copy.png"
            name.focus()
            await until(pilot, lambda: app.focused is name)
            await pilot.press("enter")
            await until(pilot, lambda: app.screen is form and bool(form.field_value("to")))
            assert form.field_value("to") == str(tmp_path / "copy.png")
            assert not (tmp_path / "copy.png").exists()
            form.query_one("#resize", Select).value = "percent"
            await until(pilot, lambda: form.query_one("#guide-percent").region.height == 1)
            form.query_one("#percent").focus()
            await pilot.press("f4")
            await pilot.wait_for_scheduled_animations()
            assert await pilot.click("#preset-50")
            await until(pilot, lambda: app.screen is form and form.field_value("percent") == "50")
            assert form.field_value("percent") == "50"
            await submit(app, pilot)
            with Image.open(tmp_path / "copy.png") as result:
                assert result.size == (20, 12)

    asyncio.run(run())


def test_guided_batch_uses_current_folder_and_preserves_cancel(app, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "inputs"
    folder.mkdir()

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            app.action_image_export()
            await choose_local(app, pilot)
            form = app.screen
            form.query_one("#source", Select).value = "directory"
            await until(pilot, lambda: form.query_one("#guide-directory").region.height == 1)
            assert await pilot.click("#guide-directory")
            await until(pilot, lambda: app.screen is not form and app.screen.is_mounted)
            assert await pilot.click("#picker-search")
            await until(pilot, lambda: app.focused is app.screen.query_one("#picker-search"))
            await pilot.press("i", "n", "p", "enter")
            await until(
                pilot, lambda: app.screen.query_one("#picker-path", Input).value == str(folder)
            )
            assert await pilot.click("#picker-confirm")
            await until(pilot, lambda: app.screen is form and bool(form.field_value("directory")))
            assert form.field_value("directory") == str(folder)
            form.query_one("#to", Input).value = str(tmp_path)
            assert await pilot.click("#guide-to")
            await until(pilot, lambda: app.screen is not form and app.screen.is_mounted)
            assert not app.screen.query("#picker-name")
            await pilot.press("escape")
            await until(pilot, lambda: app.screen is form)
            assert form.field_value("to") == str(tmp_path)

    asyncio.run(run())


def test_guided_sheet_appends_paths_containing_commas(app, tmp_path, monkeypatch):
    from imagen_cli.cli.tui.app import _convert_arguments

    monkeypatch.chdir(tmp_path)
    paths = [tmp_path / name for name in ("a,b.png", "c.png")]
    for path in paths:
        Image.new("RGB", (4, 4)).save(path)

    async def run():
        async with app.run_test(size=(140, 40)) as pilot:
            app._open_command_form("sheet", {"file": ""}, routed=True)
            await pilot.wait_for_scheduled_animations()
            form = app.screen
            for path in paths:
                form.query_one("#files").focus()
                await pilot.press("f4")
                picker = app.screen
                picker.table.move_cursor(row=picker.entries().index(path))
                await pilot.press("enter")
            assert _convert_arguments("sheet", form.values())["files"] == list(map(str, paths))

    asyncio.run(run())


async def open_more_menu(app, pilot):
    await pilot.press("f10")
    await until(
        pilot,
        lambda: (
            app.screen.is_mounted
            and bool(app.screen.query("#more-actions"))
            and isinstance(app.focused, Button)
            and app.focused.screen is app.screen
        ),
    )
    await pilot.wait_for_scheduled_animations()


async def submit(app, pilot):
    form = app.screen
    button = form.query_one("#submit", Button)
    # Textual ignores another mouse click while the previous press is active.
    await until(pilot, lambda: not button.has_class("-active"))
    assert await pilot.click(button)
    await until(pilot, lambda: app.screen is not form)
    await app.workers.wait_for_complete()
    await until(pilot, lambda: isinstance(app.screen, ResultScreen))
    return str(app.screen.body.render())


@pytest.mark.parametrize("size", [(80, 24), (100, 30), (140, 40)])
@pytest.mark.parametrize("language", ["en", "zh-CN"])
def test_more_export_interaction_and_layout(app, size, language):
    async def run():
        async with app.run_test(size=size) as pilot:
            await open_more_menu(app, pilot)
            button = app.screen.query_one("#more-image_export", Button)
            assert i18n.t("Export image", "导出图片") in str(button.label)
            assert await pilot.click(button, offset=(3, 0))
            await choose_local(app, pilot)
            await until(pilot, lambda: bool(app.screen.query("#source")))
            form = app.screen
            await until(pilot, lambda: form.focused is form.query_one("#source"))
            assert form.focused is form.query_one("#source")
            assert i18n.t("Source", "来源") in str(form.query_one("#label-source", Static).render())
            assert form.routed and not form.library
            assert {name for name, _, _ in form.fields} | {"store", "session"} == set(
                discover("image export")["input_schema"]["properties"]
            )
            await pilot.press("enter", "down", "enter")
            await until(pilot, lambda: form.query_one("#directory").region.height > 0)
            assert form.field_value("source") == "directory"
            assert form.query_one("#directory").region.height == 1
            await pilot.press("tab")
            assert form.focused is form.query_one("#directory")
            await pilot.press("enter")
            assert app.screen is form and form.focused is not form.query_one("#directory")
            form.query_one("#format", Select).value = "webp"
            form.query_one("#resize", Select).value = "dimensions"
            form.query_one("#width", Input).value = "10"
            form.query_one("#height", Input).value = "10"
            await until(pilot, lambda: form.query_one("#fit").region.height > 0)
            for widget in form.query("Input, Select, Button"):
                if widget.region.height:
                    assert widget.region.height == 1
                    assert 0 <= widget.region.x < widget.region.right <= size[0]
            for key in ("submit", "cancel"):
                assert 0 <= form.query_one("#" + key).region.y < size[1]
            await pilot.click("#submit")
            assert app.screen is form
            assert i18n.t("directory", "目录") in str(
                form.query_one("#form-status", Static).render()
            )
            await pilot.click("#cancel")
            await until(pilot, lambda: app.screen is not form)
            assert not isinstance(app.screen, ResultScreen)

    token = i18n.set_language(language)
    try:
        asyncio.run(run())
    finally:
        i18n.reset_language(token)


def test_palette_export_file_with_inferred_format(app, tmp_path):
    source = tmp_path / "source.png"
    Image.new("RGBA", (80, 40)).save(source)
    target = tmp_path / "out.jpg"

    async def run():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("colon")
            app.screen.query_one("#palette-filter", Input).value = "image export"
            await pilot.pause()
            await pilot.press("enter")
            await choose_local(app, pilot)
            await until(pilot, lambda: bool(app.screen.query("#file")))
            form = app.screen
            form.query_one("#file", Input).value = str(source)
            form.query_one("#to", Input).value = str(target)
            form.query_one("#resize", Select).value = "percent"
            form.query_one("#percent", Input).value = "12.5"
            form.query_one("#background", Input).value = "#ff0000"
            form.query_one("#max_bytes", Input).value = "2048"
            await pilot.pause()
            assert form.field_value("quality") == "85"
            assert form.field_value("resample") == "lanczos"
            text = await submit(app, pilot)
            assert str(target) in text and "10×5" in text and "85" in text
            growth = 100 * (target.stat().st_size / source.stat().st_size - 1)
            assert i18n.t("Larger by ", "增大 ") + f"{growth:.2f}%" in text
            assert "sha256" not in text
            with Image.open(target) as result:
                assert result.format == "JPEG" and result.size == (10, 5)
                assert result.getpixel((0, 0))[0] >= 250

    asyncio.run(run())


def test_recursive_export_partial_failure(app, tmp_path):
    folder, dest = tmp_path / "input", tmp_path / "output"
    (folder / "sub").mkdir(parents=True)
    Image.new("RGBA", (30, 15)).save(folder / "sub/good.png")
    (folder / "[bad].png").write_bytes(b"broken")

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            app._open_command("image export")
            await pilot.pause()
            form = app.screen
            for key, value in {
                "source": "directory",
                "recursive": "true",
                "format": "png",
                "resize": "dimensions",
                "fit": "pad",
                "resample": "nearest",
            }.items():
                form.query_one("#" + key, Select).value = value
            for key, value in {
                "directory": str(folder),
                "to": str(dest),
                "width": "20",
                "height": "20",
            }.items():
                form.query_one("#" + key, Input).value = value
            await pilot.pause()
            assert form.field_value("png_compression") == "6"
            text = await submit(app, pilot)
            assert app.screen.status == "partial_success"
            assert "[bad].png" in text and str(dest) in text and "sha256" not in text
            saved = next(item for item in app.screen.data["items"] if item["ok"])["saved_percent"]
            assert "good.png" in text and f"{abs(saved):.2f}%" in text
            with Image.open(dest / "sub/good.png") as result:
                assert result.size == (20, 20) and result.getpixel((0, 0))[3] == 0

    asyncio.run(run())


def test_lossless_export_omits_stale_fields_and_protects_destination(app, tmp_path):
    source = tmp_path / "image.png"
    Image.new("RGB", (10, 4), "green").save(source)
    target = tmp_path / "image.imagen.webp"

    async def run():
        async with app.run_test(size=(80, 24)) as pilot:
            for attempt in range(2):
                app._open_command("image export")
                await pilot.pause()
                form = app.screen
                form.query_one("#file", Input).value = str(source)
                form.query_one("#format", Select).value = "webp"
                form.query_one("#max_bytes", Input).value = "1"
                form.query_one("#lossless", Select).value = "true"
                form.query_one("#resize", Select).value = "dimensions"
                form.query_one("#width", Input).value = "20"
                form.query_one("#enlarge", Select).value = "true"
                await pilot.pause()
                assert not {"quality", "max_bytes", "fit", "recursive"} & form.values().keys()
                text = await submit(app, pilot)
                if attempt == 0:
                    assert app.screen.status == "succeeded" and str(target) in text
                    with Image.open(target) as result:
                        assert result.size == (20, 8) and result.format == "WEBP"
                    await pilot.press("escape")
                else:
                    assert app.screen.status == "conflict"
                    assert i18n.t("Destination exists", "目标已存在") in text

    asyncio.run(run())


def test_export_selected_artifact(app, tmp_path):
    source, target = tmp_path / "in.png", tmp_path / "out.png"
    Image.new("RGB", (30, 15), "red").save(source)
    session = "ses_" + "1" * 32
    app.deps.repositories.insert(
        "sessions",
        {
            "id": session,
            "name": "image",
            "version": 1,
            "created_at": "2026-10-24T00:00:00Z",
        },
    )
    assert app.deps.import_image(session, str(source))[0] == "succeeded"

    async def run():
        async with app.run_test(size=(140, 40)) as pilot:
            app._open_command("image export")
            await pilot.pause()
            form = app.screen
            assert form.field_value("source") == "artifact"
            assert form.field_value("artifact-choice") == app._current_artifact()[0]
            form.query_one("#to", Input).value = str(target)
            form.query_one("#resize", Select).value = "max_edge"
            form.query_one("#max_edge", Input).value = "10"
            await pilot.press("ctrl+enter")
            await until(pilot, lambda: isinstance(app.screen, ResultScreen))
            assert app.screen.status == "succeeded"
            with Image.open(target) as result:
                assert result.size == (10, 5)

    asyncio.run(run())


@pytest.fixture
def animation(tmp_path):
    source = tmp_path / "source.gif"
    Image.new("RGB", (64, 32), "red").save(
        source,
        save_all=True,
        append_images=[Image.new("RGB", (64, 32), "blue")],
        duration=500,
        loop=1,
    )
    return source


def test_frame_mask_opacity_and_hidden_timing(app, animation, tmp_path):
    mask, target = tmp_path / "mask.png", tmp_path / "frame.png"
    Image.new("L", (64, 32), 128).save(mask)

    async def run():
        async with app.run_test(size=(80, 24)) as pilot:
            app.action_image_export()
            await choose_local(app, pilot)
            await pilot.pause()
            form = app.screen
            assert form.query("#animated") and form.query("#alpha")
            form.query_one("#file", Input).value = str(animation)
            form.query_one("#to", Input).value = str(target)
            form.query_one("#animated", Select).value = "true"
            form.query_one("#duration_ms", Input).value = "0"
            assert await pilot.click("#submit")
            assert form.focused is form.query_one("#duration_ms")
            form.query_one("#animated", Select).value = "frame"
            form.query_one("#frame", Input).value = "1"
            form.query_one("#alpha", Select).value = "mask"
            form.query_one("#opacity", Input).value = "50"
            await pilot.pause()
            assert not form.query_one("#row-duration_ms").display
            await pilot.press("ctrl+enter")
            assert form.focused is form.query_one("#alpha_mask")
            form.query_one("#alpha_mask", Input).value = str(mask)
            assert "64×32" in await submit(app, pilot)
            with Image.open(target) as result:
                assert result.getpixel((0, 0)) == (0, 0, 255, 64)

    asyncio.run(run())


def test_animated_export_and_size_limits(app, animation, tmp_path):
    target = tmp_path / "converted.apng"

    async def run():
        async with app.run_test(size=(80, 24)) as pilot:
            app.action_image_export()
            await choose_local(app, pilot)
            await pilot.pause()
            form = app.screen
            assert form.query("#max_percent")
            form.query_one("#file", Input).value = str(animation)
            form.query_one("#to", Input).value = "out.jpg"
            form.query_one("#max_percent", Input).value = "0"
            await pilot.press("ctrl+enter")
            assert form.focused is form.query_one("#max_percent")
            form.query_one("#max_percent", Input).value = "50.5"
            form.query_one("#max_bytes", Input).value = "1024"
            await pilot.press("ctrl+enter")
            assert app.screen is form
            form.query_one("#max_bytes", Input).value = ""
            assert form.values()["max_percent"] == "50.5"
            form.query_one("#animated", Select).value = "true"
            await pilot.press("ctrl+enter")
            assert app.screen is form and "GIF" in str(form.query_one("#form-status").render())
            form.query_one("#to", Input).value = str(target)
            form.query_one("#loop", Input).value = "0"
            form.query_one("#duration_ms", Input).value = "120"
            await pilot.pause()
            assert not form.query_one("#row-max_percent").display
            text = await submit(app, pilot)
            assert str(target) in text
            saved = app.screen.data["saved_percent"]
            assert f"{abs(saved):.2f}%" in text
            with Image.open(target) as result:
                assert result.n_frames == 2 and result.info["loop"] == 0
                result.seek(1)
                assert result.info["duration"] == 120

    asyncio.run(run())


@pytest.mark.parametrize("size", [(80, 24), (100, 30), (140, 40)])
@pytest.mark.parametrize("language", ["en", "zh-CN"])
def test_video_more_fields_and_validation(app, size, language):
    async def run():
        async with app.run_test(size=size) as pilot:
            await open_more_menu(app, pilot)
            button = app.screen.query_one("#more-video_export", Button)
            assert await pilot.click(button, offset=(3, 0))
            await choose_local(app, pilot)
            await until(pilot, lambda: bool(app.screen.query("#video-export")))
            form = app.screen
            await until(pilot, lambda: form.focused is form.query_one("#file"))
            assert form.focused is form.query_one("#file")
            assert i18n.t("Export video", "导出视频") in form.heading
            for key in discover("video export")["input_schema"]["properties"]:
                if key in {"store", "session", "artifact"}:
                    assert form.routed and not form.library and not form.query("#" + key)
                else:
                    assert form.query_one("#" + key)
            await pilot.press("enter")
            assert form.focused is form.query_one("#to")
            form.query_one("#file", Input).value = "clip.mp4"
            form.query_one("#to", Input).value = "out.webm"
            form.query_one("#format", Select).value = "mp4"
            form.query_one("#resize", Select).value = "dimensions"
            await until(pilot, lambda: form.query_one("#width").region.height > 0)
            for widget in form.query("Input, Select, Button"):
                if widget.region.height:
                    assert widget.region.height == 1
                    assert 0 <= widget.region.x < widget.region.right <= size[0]
            for key in ("submit", "cancel"):
                assert 0 <= form.query_one("#" + key).region.y < size[1]
            form.query_one("#width", Input).value = "640"
            await pilot.press("ctrl+enter")
            assert form.focused is form.query_one("#to")
            form.query_one("#format", Select).value = "auto"
            form.query_one("#fps", Input).value = "nan"
            await pilot.press("ctrl+enter")
            assert form.focused is form.query_one("#fps")
            await pilot.click("#cancel")
            await until(pilot, lambda: app.screen is not form)

    token = i18n.set_language(language)
    try:
        asyncio.run(run())
    finally:
        i18n.reset_language(token)


@pytest.mark.parametrize("language", ["en", "zh-CN"])
def test_video_conflict_keeps_file_and_explains_error(app, animation, tmp_path, language):
    target = tmp_path / "clip.mp4"
    target.write_bytes(b"existing")

    async def run():
        async with app.run_test(size=(80, 24)) as pilot:
            app.action_video_export()
            await choose_local(app, pilot)
            await pilot.pause()
            app.screen.query_one("#file", Input).value = str(animation)
            app.screen.query_one("#to", Input).value = str(target)
            text = await submit(app, pilot)
            assert app.screen.status == "conflict" and target.read_bytes() == b"existing"
            assert i18n.t("Destination exists", "目标已存在") in text
            assert i18n.t("Video export failed", "视频导出失败") in str(
                app.screen.query_one(".panel-title", Static).render()
            )

    token = i18n.set_language(language)
    try:
        asyncio.run(run())
    finally:
        i18n.reset_language(token)


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg")
def test_video_palette_real_export(app, animation, tmp_path):
    target = tmp_path / "clip.gif"

    async def run():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("colon")
            app.screen.query_one("#palette-filter", Input).value = "video export"
            await pilot.pause()
            await pilot.press("enter")
            await choose_local(app, pilot)
            assert app.screen.query("#video-export")
            form = app.screen
            form.query_one("#file", Input).value = str(animation)
            form.query_one("#to", Input).value = str(target)
            form.query_one("#crf", Input).value = "not an integer"
            form.query_one("#resize", Select).value = "percent"
            form.query_one("#percent", Input).value = "50.0"
            form.query_one("#start", Input).value = "0"
            form.query_one("#duration", Input).value = "0.9"
            form.query_one("#fps", Input).value = "5"
            await pilot.pause()
            assert (
                not form.query_one("#row-crf").display and not form.query_one("#row-mute").display
            )
            text = await submit(app, pilot)
            assert "GIF" in text and "32×16" in text and str(target) in text
            assert "sha256" not in text
            with Image.open(target) as result:
                assert result.size == (32, 16) and result.n_frames > 1

    asyncio.run(run())
