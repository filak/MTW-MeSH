"""Check isolated image cleanup when the installation smoke build fails."""

from pathlib import Path
import runpy
import subprocess
import sys

import pytest


@pytest.mark.parametrize("image_exists", [False, True])
def test_failed_build_cleans_only_its_image(monkeypatch, image_exists):
    script = Path(__file__).resolve().parents[2] / "docker_install_smoke.py"
    main = runpy.run_path(str(script))["main"]
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        if command[1] == "compose":
            code = 1 if command[-2:] == ["build", "app"] else 0
        elif command[1:3] == ["image", "inspect"]:
            code = 0 if image_exists else 1
        elif command[1:3] == ["volume", "inspect"]:
            code = 1
        else:
            code = 0
        return subprocess.CompletedProcess(command, code, "", "")

    monkeypatch.setattr(sys, "argv", [str(script)])
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(AssertionError):
        main()

    build = commands[0]
    assert build[-2:] == ["build", "app"]
    project = build[build.index("-p") + 1]
    assert project.startswith("mtw-install-test-")
    image = "mtw-mesh:" + project
    down = next(
        command for command in commands if command[-2:] == ["down", "--remove-orphans"]
    )
    inspect = ["docker", "image", "inspect", image]
    assert commands.index(down) < commands.index(inspect)
    removals = [command for command in commands if command[1:3] == ["image", "rm"]]
    assert removals == ([["docker", "image", "rm", image]] if image_exists else [])
    assert not any("prune" in command or "--force" in command for command in commands)
