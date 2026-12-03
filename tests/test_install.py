import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


@pytest.mark.parametrize("npm_present", [False, True])
def test_installer_is_rerunnable_and_prints_working_hooks(tmp_path, npm_present):
    checkout = tmp_path / "checkout with 'spaces"
    checkout.mkdir()
    installer = checkout / "install.sh"
    shutil.copy2(Path(__file__).resolve().parents[1] / "install.sh", installer)
    (checkout / "dashboard").mkdir()
    hooks = checkout / "agent/src/tracora_agent/shell_integration"
    hooks.mkdir(parents=True)
    for shell, extension in (("bash", "bash"), ("zsh", "zsh")):
        (hooks / f"tracora.{extension}").write_text(f"TRACORA_TEST_SHELL={shell}\n", encoding="utf-8")

    commands = tmp_path / "commands"
    commands.mkdir()
    (commands / "dirname").symlink_to(shutil.which("dirname"))
    trace = tmp_path / "calls.jsonl"
    python = commands / "python"
    python.write_text(f"#!{sys.executable}\n" + '''
import json, os, pathlib, shutil, sys
args = sys.argv[1:]
with open(os.environ["TRACORA_INSTALL_TRACE"], "a") as stream:
    stream.write(json.dumps({"command": "python", "args": args}) + "\\n")
if args == ["-"]:
    exec(sys.stdin.read())
elif args[:2] == ["-m", "venv"]:
    target = pathlib.Path(args[2]) / "bin" / "python"
    target.parent.mkdir(parents=True)
    shutil.copy2(__file__, target)
elif args[:2] != ["-m", "pip"]:
    raise SystemExit("unexpected Python invocation")
''', encoding="utf-8")
    python.chmod(0o755)
    if npm_present:
        npm = commands / "npm"
        npm.write_text(f"#!{sys.executable}\n" + '''
import json, os, sys
with open(os.environ["TRACORA_INSTALL_TRACE"], "a") as stream:
    stream.write(json.dumps({"command": "npm", "args": sys.argv[1:], "cwd": os.getcwd()}) + "\\n")
''', encoding="utf-8")
        npm.chmod(0o755)

    env = {**os.environ, "PATH": str(commands), "TRACORA_PYTHON": str(python), "TRACORA_INSTALL_TRACE": str(trace)}
    for _ in range(2):
        result = subprocess.run(["/bin/bash", str(installer)], cwd=tmp_path, env=env, capture_output=True, text=True, check=True)
    calls = [json.loads(line) for line in trace.read_text().splitlines()]
    assert sum(call["args"][:2] == ["-m", "venv"] for call in calls) == 1
    assert sum(call["args"] == ["-m", "pip", "install", "-e", f"{checkout}[dev]"] for call in calls) == 2
    npm_calls = [call for call in calls if call["command"] == "npm"]
    if npm_present:
        assert [call["args"] for call in npm_calls] == [["install"], ["run", "build"]] * 2
        assert all(call["cwd"] == str(checkout / "dashboard") for call in npm_calls)
    else:
        assert not npm_calls
        assert "dashboard build skipped" in result.stdout

    # Execute each printed snippet against harmless stand-in hooks to verify that
    # absolute paths are quoted correctly in a checkout with spaces/apostrophes.
    lines = result.stdout.splitlines()
    for shell in ("bash", "zsh"):
        start = lines.index(f"# ~/.{shell}rc")
        snippet = "\n".join(lines[start + 1:start + 3])
        check = subprocess.run(
            ["/bin/bash", "-c", snippet + '\nprintf "%s\\n%s\\n" "$PATH" "$TRACORA_TEST_SHELL"'],
            env={**os.environ, "PATH": "/usr/bin"}, capture_output=True, text=True, check=True,
        )
        assert check.stdout.splitlines() == [f"{checkout}/.venv/bin:/usr/bin", shell]
