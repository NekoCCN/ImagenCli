"""Real Textual controls for the skills management page and command forms."""

import asyncio

import pytest
from textual.widgets import Input, Select, SelectionList, Static

from imagen_cli.application.container import Container
from imagen_cli.cli.tui.app import Deps, ResultScreen, SkillsScreen, WorkbenchApp


async def until(pilot, condition):
    """Wait for dispatched screen callbacks, not just one idle message queue."""
    async with asyncio.timeout(10):
        while True:
            await pilot.pause()
            if condition():
                return


@pytest.fixture(autouse=True)
def isolated_agent_homes(tmp_path, monkeypatch):
    """Keep inherited CI/desktop agent configuration out of filesystem checks."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home/.config"))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)


@pytest.mark.parametrize("scope", ["project", "global"])
@pytest.mark.parametrize("size", [(80, 24), (140, 40)])
def test_skills_page_lists_and_manages(tmp_path, monkeypatch, size, scope):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("CODEX_HOME", raising=False)

    async def exercise():
        with Container(workspace=str(tmp_path / "workspace")) as container:
            app = WorkbenchApp(
                Deps(container.repositories, container.artifact_store, execute=container.execute)
            )
            async with app.run_test(size=size) as pilot:
                app.action_skills()
                await until(pilot, lambda: isinstance(app.screen, SkillsScreen))
                screen = app.screen
                assert isinstance(screen, SkillsScreen)
                await until(
                    pilot,
                    lambda: screen.table.row_count > 0
                    and "Not installed" in str(screen.query_one("#skills-status", Static).render())
                    or screen.table.row_count > 0,
                )
                # Switch scope inside the page; the table re-reads for that scope.
                screen.query_one("#skills-scope", Select).value = scope
                await pilot.pause()
                await until(pilot, lambda: screen.scope == scope and screen.table.row_count > 0)
                names = [str(row["name"]) for row in screen.rows]
                assert "imagen" in names
                # Install the selected skill (first row is imagen-assets alphabetically;
                # move the cursor onto `imagen` explicitly).
                index = names.index("imagen")
                screen.table.move_cursor(row=index)
                await pilot.pause()
                screen.action_install()
                def _installed_anywhere() -> bool:
                    from imagen_cli.application import skills_service

                    return any(
                        (root / "imagen" / "SKILL.md").is_file()
                        for _agent, root in skills_service._roots(scope, screen.agents)
                    )

                await until(pilot, _installed_anywhere)
                # Update on a current copy is a no-op success path.
                screen.action_update()
                await pilot.pause()
                await until(
                    pilot,
                    lambda: "succeeded" in str(screen.query_one("#skills-status", Static).render()),
                )
                await pilot.press("escape")
                await until(pilot, lambda: not isinstance(app.screen, SkillsScreen))

    asyncio.run(exercise())


def test_skills_page_uninstall_needs_confirmation(tmp_path, monkeypatch):
    from imagen_cli.application import skills_service
    from imagen_cli.cli.tui.app import ConfirmScreen

    monkeypatch.chdir(tmp_path)
    skills_service.install_(["imagen"])

    async def exercise():
        with Container(workspace=str(tmp_path / "workspace")) as container:
            app = WorkbenchApp(
                Deps(container.repositories, container.artifact_store, execute=container.execute)
            )
            async with app.run_test(size=(100, 30)) as pilot:
                app.action_skills()
                await until(pilot, lambda: isinstance(app.screen, SkillsScreen))
                screen = app.screen
                await until(pilot, lambda: screen.table.row_count > 0)
                names = [str(row["name"]) for row in screen.rows]
                screen.table.move_cursor(row=names.index("imagen"))
                await pilot.pause()
                target = tmp_path / ".agents/skills/imagen/SKILL.md"
                assert target.is_file()
                screen.action_uninstall()
                await until(pilot, lambda: isinstance(app.screen, ConfirmScreen))
                await pilot.press("enter")  # default No
                await until(pilot, lambda: not isinstance(app.screen, ConfirmScreen))
                assert target.is_file()
                screen.action_uninstall()
                await until(pilot, lambda: isinstance(app.screen, ConfirmScreen))
                await pilot.press("y")
                await until(pilot, lambda: not target.exists())

    asyncio.run(exercise())


def test_skills_commands_open_the_dedicated_page(tmp_path, monkeypatch):
    """Every `skills ...` palette entry lands on SkillsScreen, never a form."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))

    async def exercise():
        with Container(workspace=str(tmp_path / "workspace")) as container:
            app = WorkbenchApp(
                Deps(container.repositories, container.artifact_store, execute=container.execute)
            )
            async with app.run_test(size=(100, 30)) as pilot:
                for command in ("skills", "skills list", "skills install", "skills update",
                                "skills uninstall"):
                    app._open_command(command)
                    await until(pilot, lambda: isinstance(app.screen, SkillsScreen))
                    assert isinstance(app.screen, SkillsScreen)
                    await pilot.press("escape")
                    await until(pilot, lambda: not isinstance(app.screen, SkillsScreen))

    asyncio.run(exercise())


def test_invalid_command_form_retains_values(tmp_path):
    async def exercise():
        with Container(workspace=str(tmp_path / "workspace")) as container:
            app = WorkbenchApp(
                Deps(container.repositories, container.artifact_store, execute=container.execute)
            )
            async with app.run_test() as pilot:
                app._open_command("providers")
                await until(pilot, lambda: bool(app.screen.query("#limit")))
                screen = app.screen
                screen.query_one("#limit", Input).value = "oops"
                await pilot.press("ctrl+enter")
                await pilot.pause()
                assert app.screen is screen
                assert screen.query_one("#limit", Input).value == "oops"
                screen.query_one("#limit", Input).value = "3"
                await pilot.press("ctrl+enter")
                await until(pilot, lambda: isinstance(app.screen, ResultScreen))
                assert app.screen is not screen

    asyncio.run(exercise())


def test_scope_change_filters_agent_targets(tmp_path, monkeypatch):
    """Switching scope drops ticks for agents the new scope does not support."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))

    async def exercise():
        with Container(workspace=str(tmp_path / 'workspace')) as container:
            app = WorkbenchApp(Deps(container.repositories, container.artifact_store,
                                    execute=container.execute))
            async with app.run_test(size=(100, 40)) as pilot:
                app.action_skills()
                await until(pilot, lambda: isinstance(app.screen, SkillsScreen))
                screen = app.screen
                picker = screen.query_one('#skills-agents', SelectionList)
                picker.focus()
                picker.deselect_all()
                await pilot.pause()
                picker.toggle('eve')  # project-only
                await pilot.pause()
                assert screen.agents == ['eve']
                screen.query_one('#skills-scope', Select).value = 'global'
                await pilot.pause()
                assert 'eve' not in screen.agents
                assert screen.agents == []

    asyncio.run(exercise())


@pytest.mark.parametrize("timeout", ["-1", "0", "bad", "86401"])
def test_invalid_shared_options_keep_form_open(tmp_path, timeout):
    async def exercise():
        with Container(workspace=str(tmp_path / "workspace")) as container:
            app = WorkbenchApp(Deps(container.repositories, container.artifact_store,
                                    execute=container.execute))
            async with app.run_test() as pilot:
                app._open_command('job wait')
                await until(pilot, lambda: bool(app.screen.query('#job_id')))
                form = app.screen
                form.query_one('#job_id', Input).value = 'job_' + 'a' * 32
                form.query_one('#timeout', Input).value = timeout
                await pilot.press('ctrl+enter')
                await pilot.pause()
                assert app.screen is form
                assert form.query_one('#timeout', Input).value == timeout

    asyncio.run(exercise())
