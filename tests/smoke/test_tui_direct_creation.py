import asyncio
import base64
import json

import httpx
import pytest

from imagen_cli.application.container import Container
from imagen_cli.application.session_service import SessionService
from tests.contract.test_parameter_alignment import OPENAI, seed

pytest.importorskip("textual")

from textual.widgets import Input  # noqa: E402

from imagen_cli.cli.tui.app import ConfirmScreen, Deps, ResultScreen, WorkbenchApp  # noqa: E402
from imagen_cli.cli.tui.forms import CreationForm  # noqa: E402
from tests.smoke.test_tui import until  # noqa: E402


def test_ambiguous_provider_keeps_prompt_until_chosen(tmp_path):
    async def exercise(app):
        async with app.run_test(size=(80, 24)) as pilot:
            app._open_command("generate")
            await until(pilot, lambda: isinstance(app.screen, CreationForm))
            form = app.screen
            form.query_one("#prompt", Input).value = "sky"
            await pilot.press("ctrl+enter")
            assert app.screen is form and form.values()["prompt"] == "sky"
            assert form.focused is form.query_one("#profile")

    workspace, _ = seed(tmp_path, OPENAI)
    with Container(workspace=str(workspace)) as container:
        row = container.repositories.get("profiles", "local", include_private=True)
        container.repositories.insert("profiles", {**row, "id": "second", "name": "second"})
        session = SessionService(container.repositories, container.artifact_store).create_session(
            "blank"
        )
        deps = Deps(
            container.repositories,
            container.artifact_store,
            execute=container.execute,
            workspace_root=workspace,
        )
        app = WorkbenchApp(deps)
        app.current = session.id
        asyncio.run(exercise(app))
        assert not container.repositories.list("jobs")


def test_creation_and_batch_use_the_same_dispatch_policy_as_cli(tmp_path, monkeypatch, png_bytes):
    workspace, _ = seed(tmp_path, OPENAI)
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(
            200, json={"data": [{"b64_json": base64.b64encode(png_bytes).decode()}]}
        )

    monkeypatch.setenv("IMAGEN_KEY", "offline-only")
    monkeypatch.setattr(httpx, "HTTPTransport", lambda **kw: httpx.MockTransport(respond))

    async def exercise(app):
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("g")
            await until(pilot, lambda: isinstance(app.screen, CreationForm))
            app.screen.query_one("#prompt", Input).value = "flower"
            await pilot.press("ctrl+enter")
            await app.workers.wait_for_complete()
            await until(pilot, lambda: not app.planning)
            assert len(requests) == 1 and len(app.film_items) == 1
            assert app.film_index == 0
            app._open_command("batch submit")
            await until(pilot, lambda: bool(app.screen.query("#requests")))
            app.screen.query_one("#requests", Input).value = json.dumps(
                [
                    {
                        "schema_version": 1,
                        "operation": "generate",
                        "session": "poster",
                        "prompt": "sky",
                    }
                ]
            )
            await pilot.press("ctrl+enter")
            await until(pilot, lambda: isinstance(app.screen, ConfirmScreen))
            assert len(requests) == 1
            await pilot.press("y")
            await until(pilot, lambda: isinstance(app.screen, ResultScreen))
            assert len(requests) == 2

    with Container(workspace=str(workspace)) as container:
        deps = Deps(
            container.repositories,
            container.artifact_store,
            execute=container.execute,
            workspace_root=workspace,
        )
        asyncio.run(exercise(WorkbenchApp(deps)))
