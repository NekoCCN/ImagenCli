import hashlib

import pytest
from PIL import Image

from imagen_cli.application.container import Container
from imagen_cli.cli.human import render
from tests.contract.test_creation_planning_cli import seed
from tests.integration.test_local_cli import invoke


@pytest.mark.parametrize("command", ["generate", "edit"])
def test_attach_paths_and_artifacts_in_one_ordered_edit(tmp_path, command, png_bytes):
    workspace = tmp_path / "work"
    seed(workspace, tmp_path)
    image = tmp_path / "蓝 色,1.jpg"
    Image.new("RGB", (2, 2), "blue").save(image)
    identity = "art_" + "4" * 32
    with Container(workspace=str(workspace)) as container:
        container.artifact_store.stage(identity, png_bytes)
        container.artifact_store.publish(identity)
    code, result = invoke(
        workspace,
        command,
        "--session",
        "poster",
        "--prompt",
        "Use 1 and 3 to edit 2",
        "--plan-only",
        "--input",
        str(image),
        "--input",
        f"artifact:{identity}",
        "--input",
        f"file:{image}",
    )
    assert code == 6 and result["status"] == "approval_required"
    plan = result["data"]["plan"]
    assert plan["operation"] == "edit"
    assert plan["normalized_parameters"]["count"] == 1
    assert plan["input_hashes"] == [
        hashlib.sha256(data).hexdigest()
        for data in (image.read_bytes(), png_bytes, image.read_bytes())
    ]
    first, second, third = plan["portable_context"]["input_artifact_ids"]
    assert second == identity
    text = render(result)
    assert text.index(first) < text.index(second) < text.index(third)
    assert str(image) not in text
    with Container(workspace=str(workspace)) as container:
        assert not container.repositories.list("jobs")


def test_inline_prompt_is_literal_and_exclusive(tmp_path):
    workspace = tmp_path / "work"
    prompt = seed(workspace, tmp_path)
    args = ["generate", "--session", "poster", "--prompt", str(prompt), "--dry-run"]
    code, result = invoke(workspace, *args)
    assert code == 0 and result["data"]["plan"]["operation"] == "generate"
    assert not result["data"]["plan"]["input_hashes"]
    assert invoke(workspace, *args, "--prompt-file", str(prompt))[0] == 2
    assert invoke(workspace, *args, "--prompt-stdin")[0] == 2
