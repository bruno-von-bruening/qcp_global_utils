import json
import sys

from qcp_global_utils.shell_processes.execution import run_shell_command


def test_argument_sequence_preserves_tokens_and_uses_normal_capture(tmp_path):
    arguments = ["two words", "(paren)", "$HOME", "a;b", ">", "it's", ""]
    result = run_shell_command(
        [sys.executable, "-c", "import json, sys; print(json.dumps(sys.argv[1:]))", *arguments],
        positional_args=["extra argument"],
        keyword_args={"label": "two words"},
        stdout_file=str(tmp_path / "stdout"),
        stderr_file=str(tmp_path / "stderr"),
    )

    assert result["returncode"] == 0
    assert json.loads(result["stdout"][0]) == [*arguments, "extra argument", "--label", "two words"]
