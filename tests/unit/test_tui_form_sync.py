import asyncio
from unittest.mock import Mock

import pytest
from textual.widgets import Input, Select, Static

from imagen_cli.application.container import Container
from imagen_cli.cli.tui.app import Deps, WorkbenchApp


@pytest.fixture
def app(tmp_path):
    with Container(workspace=str(tmp_path)) as container:
        yield WorkbenchApp(Deps(container.repositories, container.artifact_store, execute=Mock()))


def seed(app, provider="openai"):
    app.deps.repositories.insert(
        "profiles",
        {
            "id": "p1",
            "name": "p1",
            "provider": provider,
            "family": "images" if provider == "openai" else "generate_image",
            "base_url": "https://example.test/v1",
            "model_default": "manual",
            "credential_ref": "env:KEY",
            "trust_policy": {},
            "revision": 1,
        },
    )


def test_palette_profile_set_allows_new_id(app):
    async def run():
        async with app.run_test() as pilot:
            app._open_command("profile set")
            await pilot.pause()
            app.screen.query_one("#profile", Input).value = "new"
            assert app.screen.values()["profile"] == "new"

    asyncio.run(run())


@pytest.mark.parametrize("action", ["duplicate", "revision", "stale"])
def test_profile_conflicts_never_store_secrets(app, action):
    seed(app)
    secret = Mock(return_value="private:unused")
    app.deps.secret_ref = secret

    async def run():
        async with app.run_test() as pilot:
            await pilot.press("v", "u" if action == "stale" else "a")
            await pilot.pause()
            form = app.screen
            if action == "stale":
                assert form.query_one("#profile", Input).disabled
                assert form.query_one("#revision", Input).disabled
                form.query_one("#credential_mode", Select).value = "key"
                app.deps.repositories.update("profiles", "p1", {"revision": 2})
            else:
                form.query_one("#profile", Input).value = "p1" if action == "duplicate" else "p2"
                form.query_one("#model_default", Input).value = "replacement"
                if action == "revision":
                    form.query_one("#revision", Input).value = "2"
            form.query_one("#api_key", Input).value = "dummy"
            form.submit()
            await pilot.pause()
            secret.assert_not_called()
            assert app.deps.repositories.get("profiles", "p1")["model_default"] == "manual"
            assert app.deps.repositories.get("profiles", "p2") is None

    asyncio.run(run())


def test_novelai_pixel_default(app):
    seed(app, "novelai")
    assert app._pixel_default("p1", "manual") == ""


def test_novelai_refuses_explicit_size_and_dimensions(app):
    seed(app, "novelai")

    async def run():
        async with app.run_test() as pilot:
            form = app._creation_form(
                "Generate",
                [
                    ("prompt", "", "draw"),
                    ("profile", "", "p1"),
                    ("model", "", "manual"),
                    ("size", "", "1024x1024"),
                ],
                optional={"size"},
            )
            await app.push_screen(form)
            form.query_one("#nai_width", Input).value = "832"
            form.query_one("#nai_height", Input).value = "1216"
            form.submit()
            await pilot.pause()
            assert app.screen is form
            assert "size" in str(form.query_one("#form-status", Static).content)
            form.query_one("#size", Input).value = ""
            form.submit()
            await pilot.pause()
            assert app.screen is not form

    asyncio.run(run())
