import asyncio
import json
import os
from hashlib import sha256
from pathlib import Path

import pytest
from PIL import Image

from imagen_cli import i18n
from imagen_cli.application.container import Container
from imagen_cli.cli.options import SharedOptions

pytest.importorskip("textual")

from textual import events  # noqa: E402
from textual.widgets import Button, DataTable, Input, Select, Static  # noqa: E402

from imagen_cli.cli.tui.app import (  # noqa: E402
    Deps,
    FilePickerScreen,
    PlanScreen,
    WorkbenchApp,
)
from imagen_cli.cli.tui.forms import CreationForm  # noqa: E402
from tests.smoke.test_tui import until  # noqa: E402


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    with Container(workspace=str(tmp_path / "work")) as container:
        deps = Deps(
            container.repositories,
            container.artifact_store,
            execute=container.execute,
            workspace_root=container.resolved_workspace.root,
            options=SharedOptions(dry_run=True),
        )
        for provider, family, model in (
            ("openai", "images", "gpt-image-2"),
            ("gemini", "generate_content", "gemini-3.1-flash-image"),
            ("novelai", "generate_image", "nai-diffusion-4-5-full"),
        ):
            assert (
                deps.profile_set(
                    {
                        "profile": provider,
                        "provider": provider,
                        "family": family,
                        "base_url": "https://offline.invalid",
                        "model_default": model,
                        "credential_ref": "env:OFFLINE_ONLY",
                    }
                )[0]
                == "succeeded"
            )
        session = deps.create_session("studio", profile="openai")
        local = tmp_path / "图, [one].png"
        Image.new("RGBA", (24, 16), (255, 0, 0, 128)).save(local)
        yield WorkbenchApp(deps), session["id"], local


async def wait_for_preview(pilot):
    # The screen stack changes before PlanScreen.on_mount finishes.
    await until(
        pilot,
        lambda: (
            isinstance(pilot.app.screen, PlanScreen)
            and pilot.app.screen.is_mounted
            and pilot.app.screen.query_one("#plan-cancel", Button).region.height > 0
        ),
    )


async def pick_file(pilot, source):
    form = pilot.app.screen
    await pilot.wait_for_scheduled_animations()
    assert await pilot.click("#edit-file")
    await until(pilot, lambda: isinstance(pilot.app.screen, FilePickerScreen))
    picker = pilot.app.screen
    picker.table.move_cursor(row=picker.entries().index(source))
    await pilot.press("enter")
    await until(pilot, lambda: pilot.app.screen is form)


def test_clipboard_image_requires_gesture_and_survives_form_dismissal(studio, monkeypatch):
    from imagen_cli.cli.tui import clipboard_image

    app, _, source = studio
    png = source.read_bytes()
    calls = []

    def read_image():
        calls.append(True)
        return png if len(calls) == 2 else None

    monkeypatch.setattr(clipboard_image, "clipboard_png", read_image)

    async def run():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("g")
            form = app.screen
            prompt = form.query_one("#prompt", Input)
            await until(pilot, lambda: app.focused is prompt)
            app.copy_to_clipboard("red")
            await pilot.press("ctrl+v")
            assert prompt.value == "red" and not calls
            assert await pilot.click("#edit-paste")
            await until(
                pilot, lambda: len(calls) == 1 and not form.query_one("#edit-paste").disabled
            )
            assert not form.values().get("inputs")
            prompt.focus()
            await pilot.press("f6")
            await until(pilot, lambda: bool(form.values().get("inputs")))
            [value] = json.loads(form.values()["inputs"])
            pasted = Path(value.removeprefix("file:"))
            assert len(calls) == 2 and pasted.read_bytes() == png
            assert not pasted.is_relative_to(app.deps.workspace_root)
            if os.name == "posix":
                assert not (pasted.parent.stat().st_mode & 0o077)
                assert not (pasted.stat().st_mode & 0o077)
            assert not app.deps.repositories.list("artifacts")
            await pilot.press("ctrl+enter")
            await wait_for_preview(pilot)
            assert app.screen.plan["input_hashes"] == [sha256(png).hexdigest()]
            assert app.screen.plan["operation"] == "edit"
        assert not pasted.parent.exists()

    asyncio.run(run())


@pytest.mark.parametrize("key", ["g", "m"])
def test_prompt_accepts_text_and_dropped_paths_in_order(studio, tmp_path, key):
    app, _, source = studio
    other = tmp_path / "a photo.png"
    Image.new("RGB", (7, 4), "purple").save(other)

    async def run():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press(key)
            form = app.screen
            prompt = form.query_one("#prompt", Input)
            assert form.query("#edit-file")
            await until(pilot, lambda: app.focused is prompt)
            app.post_message(events.Paste("combine these photos"))
            await until(pilot, lambda: prompt.value == "combine these photos")
            app.post_message(events.Paste(str(source)))
            await pilot.pause()
            assert prompt.value == "combine these photos"
            app.post_message(events.Paste(f"'{other}' '{source}' "))
            table = form.query_one("#edit-inputs", DataTable)
            await until(pilot, lambda: table.row_count == 3)
            assert app.focused is prompt
            assert i18n.t("Edit", "编辑") in str(form.query_one("#edit-limit", Static).render())
            await pilot.press("ctrl+enter")
            await wait_for_preview(pilot)
            assert app.screen.plan["operation"] == "edit"
            assert app.screen.plan["prompt_snapshot"] == "combine these photos"
            assert app.screen.plan["input_hashes"] == [
                sha256(path.read_bytes()).hexdigest() for path in (source, other, source)
            ]

    asyncio.run(run())


def test_generate_reverts_to_text_only_when_attachments_are_removed(studio):
    app, session, source = studio
    assert app.deps.import_image(session, str(source))[0] == "succeeded"

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press("g")
            form = app.screen
            assert form.query_one("#edit-inputs", DataTable).row_count == 0
            form.query_one("#prompt", Input).value = "red"
            await pick_file(pilot, source)
            assert await pilot.click("#edit-library")
            await until(pilot, lambda: bool(app.screen.query("#edit-artifacts")))
            await pilot.press("enter")
            await until(pilot, lambda: app.screen is form)
            assert form.query_one("#edit-inputs", DataTable).row_count == 2
            await pilot.press("delete", "delete", "ctrl+enter")
            await wait_for_preview(pilot)
            assert app.screen.plan["operation"] == "generate"
            assert app.screen.plan["input_hashes"] == []

    asyncio.run(run())


@pytest.mark.parametrize("size,lang", [((80, 24), "zh-CN"), ((80, 24), "en"), ((140, 40), "en")])
def test_empty_session_edits_a_file_without_import(studio, size, lang):
    app, session, source = studio

    async def run():
        async with app.run_test(size=size) as pilot:
            await until(pilot, lambda: app.current == session)
            if size[0] < 140:
                await pilot.press("f10")
                await pilot.wait_for_scheduled_animations()
                assert not app.screen.query_one("#more-edit", Button).disabled
                assert await pilot.click("#more-edit")
            else:
                assert not app.query_one("#action-edit", Button).disabled
                assert await pilot.click("#action-edit")
            await until(pilot, lambda: isinstance(app.screen, CreationForm))
            form = app.screen
            assert form.query_one("#edit-library", Button).disabled
            assert form.query_one("#edit-file").region.height == 1
            assert (
                form.query_one("#edit-remove").region.right
                <= form.query_one("EditInputs").region.right
            )
            form.query_one("#prompt", Input).value = "paint"
            await pilot.press("ctrl+enter")
            assert app.screen is form
            await pick_file(pilot, source)
            assert not app.deps.repositories.list("artifacts")
            await pilot.press("ctrl+enter")
            await wait_for_preview(pilot)
            assert app.screen.plan["session_id"] == session
            assert app.screen.plan["input_hashes"] == [sha256(source.read_bytes()).hexdigest()]
            assert app.screen.query_one("#plan-execute", Button).disabled
            assert await pilot.click("#plan-cancel")
            await until(pilot, lambda: not isinstance(app.screen, PlanScreen))
            assert i18n.t("Preview ready", "预览完成") in str(app.status.content)
            assert not app.deps.repositories.list("jobs")

    token = i18n.set_language(lang)
    try:
        asyncio.run(run())
    finally:
        i18n.reset_language(token)


def test_edit_preserves_mixed_order_across_provider_changes(studio, tmp_path):
    app, session, source = studio
    for color in ("green", "blue"):
        saved = tmp_path / f"{color}.png"
        Image.new("RGB", (12, 16), color).save(saved)
        assert app.deps.import_image(session, str(saved))[0] == "succeeded"

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await until(pilot, lambda: len(app.film_items) == 2)
            first, second = [row["id"] for row in app.film_items]
            app.action_previous_artifact()
            await pilot.press("m")
            form = app.screen
            assert isinstance(form, CreationForm)
            table = form.query_one("#edit-inputs", DataTable)
            assert table.row_count == 1
            form.query_one("#prompt", Input).value = "combine"
            await pick_file(pilot, source)
            assert await pilot.click("#edit-up")
            assert await pilot.click("#edit-library")
            await until(pilot, lambda: bool(app.screen.query("#edit-artifacts")))
            await pilot.press("down", "enter")
            await until(pilot, lambda: app.screen is form and table.row_count == 3)
            table.focus()
            await pilot.press("ctrl+up")
            assert table.cursor_row == 1
            await pilot.press("ctrl+down")
            assert table.cursor_row == 2
            profile = form.query_one("#profile", Select)
            limit = form.query_one("#edit-limit", Static)
            assert "3/16" in str(limit.render())
            profile.value = "novelai"
            await until(pilot, lambda: "3/1 " in str(limit.render()))
            assert not form.query("#nai_primary")
            form.query_one("#nai_strength", Input).value = "0.5"
            form.query_one("#nai_noise", Input).value = "0.1"
            await pilot.press("ctrl+enter")
            assert app.screen is form and table.row_count == 3
            profile.value = "gemini"
            await until(pilot, lambda: "3/14" in str(limit.render()))
            form.query_one("#model-choice", Select).value = "custom"
            await pilot.pause()
            form.query_one("#model", Input).value = "gateway/gemini-2.5-flash-image"
            await until(pilot, lambda: "3/100" in str(limit.render()))
            profile.value = "openai"
            await until(pilot, lambda: "3/16" in str(limit.render()))
            form.query_one("#count", Input).value = "2"
            await pilot.press("ctrl+enter")
            await wait_for_preview(pilot)
            plan = app.screen.plan
            local, *ordered = plan["portable_context"]["input_artifact_ids"]
            assert ordered == [first, second]
            assert app.deps.store.get(local).read_bytes() == source.read_bytes()
            assert plan["normalized_parameters"]["count"] == 2
            summary = str(app.screen.query_one("#plan-images", Static).render())
            assert summary.index(local) < summary.index(first) < summary.index(second)
            assert i18n.t("Outputs 2", "输出 2") in summary

    asyncio.run(run())


def test_flash_recommendation_allows_four_explicit_inputs(studio):
    app, session, source = studio
    saved = app.deps.import_image(session, str(source))[1]["artifact"]["id"]

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press("m")
            form = app.screen
            form.query_one("#prompt", Input).value = "collage"
            form.query_one("#profile", Select).value = "gemini"
            await until(pilot, lambda: form.field_value("model") == "gemini-3.1-flash-image")
            form.query_one("#model-choice", Select).value = "custom"
            await until(pilot, lambda: form.query_one("#model").display)
            form.query_one("#model", Input).value = "gemini-2.5-flash-image"
            button = form.query_one("#edit-library", Button)
            for _ in range(3):
                await until(pilot, lambda: not button.has_class("-active"))
                assert await pilot.click(button)
                await until(pilot, lambda: bool(app.screen.query("#edit-artifacts")))
                await pilot.press("enter")
                await until(pilot, lambda: app.screen is form)
            hint = str(form.query_one("#edit-limit", Static).render())
            assert "4/100" in hint and "3" in hint
            assert form.field_value("image_size") == form.field_value("aspect_ratio") == ""
            await pilot.press("ctrl+enter")
            await wait_for_preview(pilot)
            assert app.screen.plan["portable_context"]["input_artifact_ids"] == [saved] * 4

    asyncio.run(run())


@pytest.mark.parametrize("key,operation", [("g", "generate"), ("m", "edit")])
def test_novelai_keeps_references_separate_after_removal(studio, key, operation):
    app, session, source = studio
    saved = app.deps.import_image(session, str(source))[1]["artifact"]["id"]
    calls = []
    app.deps.workspace_root = None

    def record(command, arguments):
        calls.append((command, arguments))
        return "planned", {}

    app.deps.execute = record

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press(key)
            form = app.screen
            await pick_file(pilot, source)
            assert await pilot.click("#edit-remove")
            form.query_one("#profile", Select).value = "novelai"
            await until(pilot, lambda: form.query_one("#nai_reference").display)
            form.query_one("#prompt", Input).value = "draw"
            if operation == "edit":
                form.query_one("#nai_strength", Input).value = "0.5"
                form.query_one("#nai_noise", Input).value = "0.1"
            form.query_one("#nai_reference", Select).value = saved
            form.query_one("#nai_role", Select).value = "vibe"
            await pilot.press("ctrl+enter")
            await until(pilot, lambda: bool(calls))
            [(command, payload)] = calls
            assert command == payload["operation"] == operation
            if operation == "edit":
                assert payload["inputs"] == ["artifact:" + saved]
            else:
                assert "inputs" not in payload
            assert payload["references"] == ["artifact:" + saved]
            assert payload["reference_options"] == [{"kind": "vibe", "settings": {}}]

    asyncio.run(run())
