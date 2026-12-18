"""Plan handoff preserves execution controls and reports incomplete output."""

import asyncio

import pytest

from imagen_cli.application.container import Container
from imagen_cli.cli.options import SharedOptions

pytest.importorskip("textual")

from imagen_cli.cli.tui import app as tui  # noqa: E402


@pytest.fixture
def workbench(tmp_path):
    with Container(workspace=str(tmp_path)) as container:
        yield tui.WorkbenchApp(
            tui.Deps(container.repositories, container.artifact_store, execute=container.execute)
        )


@pytest.mark.parametrize("command", ["generate", "edit"])
def test_plan_execution_only_inherits_timeout(workbench, monkeypatch, command):
    calls = []

    def executor(deps, options=None, progress=None):
        def execute(name, arguments):
            calls.append((name, options))
            if name == command:
                return "approval_required", {"plan": {"id": "plan-test"}}
            return "succeeded", {"job": {"state": "succeeded"}}

        return execute

    monkeypatch.setattr(tui, "_executor", executor)

    async def exercise():
        async with workbench.run_test() as pilot:
            options = SharedOptions(timeout=600, dry_run=True, wait=True)
            workbench._run_command_worker(command, {}, options)
            await workbench.workers.wait_for_complete()
            await pilot.pause()
            assert isinstance(workbench.screen, tui.PlanScreen)
            workbench.screen.approved = True
            workbench.screen.action_execute()
            await workbench.workers.wait_for_complete()
            await pilot.pause()
            assert calls == [(command, options), ("plan execute", SharedOptions(timeout=600))]
            assert workbench.deps.options is None

    asyncio.run(exercise())


def test_partial_execution_warns_after_dismissal(workbench):
    async def exercise():
        async with workbench.run_test() as pilot:
            workbench._push_plan("approval_required", {"plan": {"id": "plan-test"}})
            await pilot.pause()
            job = {"id": "job-test", "state": "partial_success"}
            workbench.screen._finish(("partial_success", {"job": job}), None)
            await pilot.pause()
            assert not isinstance(workbench.screen, tui.PlanScreen)
            assert "partial_success" in str(workbench.status.content)
            assert workbench.status.content.style == tui._TONES["info"]

    asyncio.run(exercise())


def test_vibe_planned_is_not_an_error(workbench):
    async def exercise():
        async with workbench.run_test() as pilot:
            workbench._command_done("vibe plan", "planned", {})
            await pilot.pause()
            assert isinstance(workbench.screen, tui.ResultScreen)
            assert workbench.status.content.style == tui._TONES["ok"]

    asyncio.run(exercise())
