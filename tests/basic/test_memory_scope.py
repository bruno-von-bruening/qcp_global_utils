import subprocess
import sys
from unittest.mock import patch

import pytest

from qcp_global_utils.shell_processes.memory_scope import (
    run_in_memory_scope,
    validate_memory_limit,
)


@pytest.mark.parametrize("value,expected", [(1, "1"), ("25", "25"), ("2k", "2K"),
                                           ("3M", "3M"), ("4g", "4G"), ("5T", "5T")])
def test_validate_memory_limit(value, expected):
    assert validate_memory_limit(value) == expected


@pytest.mark.parametrize("value", [0, "0G", "-1", "1.5G", "1GB", "", " 2G", True])
def test_invalid_limit_prevents_launch(value):
    with patch.object(subprocess, "run") as launch, pytest.raises(ValueError):
        run_in_memory_scope(["unused"], value)
    launch.assert_not_called()


def test_scoped_command():
    argv = ["worker", "two words", "$HOME", "--flag"]
    with patch.object(subprocess, "run", autospec=True) as launch:
        assert run_in_memory_scope(argv, "8g") is launch.return_value
        launch.assert_called_once_with([
            "systemd-run", "--user", "--scope", "--expand-environment=no",
            "--property=MemoryMax=8G", "--", *argv,
        ], check=True)


def test_direct_launch(tmp_path, monkeypatch, capfd):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MEMORY_SCOPE_TEST", "inherited")
    script = "import os; print(os.getcwd(), os.environ['MEMORY_SCOPE_TEST'])"
    assert run_in_memory_scope([sys.executable, "-c", script]).returncode == 0
    assert capfd.readouterr().out.strip() == f"{tmp_path} inherited"


def test_direct_launch_preserves_literal_arguments(capfd):
    script = "import sys; print(repr(sys.argv[1:]))"
    arguments = ["two words", "(paren)", "$HOME", "a;b"]
    run_in_memory_scope([sys.executable, "-c", script, *arguments])
    assert capfd.readouterr().out.strip() == repr(arguments)


def test_failure_propagates():
    with pytest.raises(subprocess.CalledProcessError) as error:
        run_in_memory_scope([sys.executable, "-c", "raise SystemExit(7)"])
    assert error.value.returncode == 7
