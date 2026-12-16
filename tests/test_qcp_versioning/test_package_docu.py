import sys
from stat import S_IMODE
from types import SimpleNamespace

import pytest

from qcp_versioning import package_docu


REPO = "git+ssh://git@github.com/bruno-von-bruening/qcp_objects.git"
PIN = f"{REPO}@d538672fe"
SELF_PIN = "git+ssh://git@github.com/bruno-von-bruening/qcpAPI.git@abcdef123"
RECIPE = f"""\
# Canonical recipe
name: "example"
channels:
  - defaults
dependencies:
  - python=3.11 # conda dependency
  - pip:
    - .. # install the checkout
    - '{REPO}@0000000' # project pin
    - requests # unrelated pip dependency
    - {REPO}.extra@1111111
"""


@pytest.mark.parametrize("deps", [None, [], ["python=3.11", "numpy", {"other": ["value"]}]])
def test_update_env_adds_pip_section_without_losing_dependencies(deps):
    env = {"name": "example"}
    if deps is not None:
        env["dependencies"] = deps

    updated = package_docu.update_env(env, {"qcp_objects": PIN})

    assert updated["name"] == "test_example"
    assert updated["dependencies"] == [*(deps or []), {"pip": [PIN]}]
    assert env == ({"name": "example", "dependencies": deps} if deps is not None else {"name": "example"})


@pytest.mark.parametrize("self_install", ["..", "../", "-e ..", "--editable=.", "."])
def test_update_env_replaces_relative_self_install_only_when_requested(self_install):
    env = {"name": "example", "dependencies": ["pip", {"pip": [self_install, "../other", "requests"]}]}

    stock = package_docu.update_env(env, {}, name="worker")
    worker = package_docu.update_env(env, {}, name="worker", self_pin=SELF_PIN)

    assert stock["dependencies"][1]["pip"] == [self_install, "../other", "requests"]
    assert worker["dependencies"][1]["pip"] == [SELF_PIN, "../other", "requests"]
    assert package_docu.update_env(worker, {}, name="worker", self_pin=SELF_PIN) == worker


def test_worker_export_coalesces_checkout_and_remote_self_installs():
    previous = "git+https://github.com/bruno-von-bruening/qcpAPI.git@0000000"
    env = package_docu.make_special_yaml().load(f"""\
name: example
dependencies:
  - pip:
    - -e .. # local checkout
    - requests # keep requests
    - {previous} # keep self pin here
    - {SELF_PIN}
    - {PIN}
""")
    remotes = {"qcpAPI": SELF_PIN, "qcp_objects": PIN}
    worker = package_docu.update_env(env, remotes, name="worker", self_pin=SELF_PIN)

    assert worker["dependencies"][0]["pip"] == ["requests", SELF_PIN, PIN]
    assert env["dependencies"][0]["pip"] == ["-e ..", "requests", previous, SELF_PIN, PIN]
    assert package_docu.update_env(worker, remotes, name="worker", self_pin=SELF_PIN) == worker
    comments = worker["dependencies"][0]["pip"].ca.items
    assert comments[0][0].value.strip() == "# keep requests"
    assert comments[1][0].value.strip() == "# keep self pin here"


@pytest.fixture
def recipe(tmp_path, monkeypatch):
    path = tmp_path / "recipe.yaml"
    path.write_text(RECIPE)
    path.chmod(0o640)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(package_docu, "load_version", lambda name: "0.2.1.dev18+gd538672fe")
    return path


def test_in_place_cli_changes_only_pin_and_is_a_no_op_on_retry(recipe, monkeypatch):
    def run():
        package_docu.main_parser("qcpAPI", ["qcp_objects"])

    monkeypatch.setattr(sys, "argv", ["qcp_export_envo.py", "-f", str(recipe), "--in-place"])
    run()

    assert recipe.read_text() == RECIPE.replace(f"{REPO}@0000000", PIN)
    assert S_IMODE(recipe.stat().st_mode) == 0o640
    assert list(recipe.parent.iterdir()) == [recipe]
    before = recipe.stat()
    run()
    after = recipe.stat()
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)


def test_in_place_cleans_up_if_replace_fails(recipe, monkeypatch):
    def fail_replace(source, target):
        assert source.parent == recipe.parent
        assert target == recipe
        assert target.read_text() == RECIPE
        assert PIN in source.read_text()
        raise OSError("replace failed")

    monkeypatch.setattr(package_docu.os, "replace", fail_replace)
    with pytest.raises(OSError, match="replace failed"):
        package_docu.main("qcpAPI", ["qcp_objects"], str(recipe), test=False, in_place=True)
    assert recipe.read_text() == RECIPE
    assert list(recipe.parent.iterdir()) == [recipe]


def test_in_place_export_pins_a_tagged_build(recipe, monkeypatch):
    monkeypatch.setattr(package_docu, "load_version", lambda name: "0.2.0")
    monkeypatch.setitem(sys.modules, "qcp_objects._version", SimpleNamespace(__commit_id__="gd538672fe"))

    package_docu.main_parser("example", ["qcp_objects"], argv=["--in-place", "-f", str(recipe)])

    assert recipe.read_text() == RECIPE.replace(f"{REPO}@0000000", PIN)


def test_default_cli_still_exports_a_separate_recipe_and_version_report(recipe, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["qcp_export_envo.py", "-f", str(recipe)])
    package_docu.main_parser("qcpAPI", ["qcp_objects"])

    assert recipe.read_text() == RECIPE
    exported = package_docu.yaml.load(recipe.with_name("test_recipe.yaml").read_text())
    assert exported["name"] == "test_example"
    assert PIN in exported["dependencies"][1]["pip"]
    assert recipe.with_name("package_versions.yaml").is_file()


def test_in_place_cli_requires_recipe(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["qcp_export_envo.py", "--in-place"])
    with pytest.raises(SystemExit) as exc:
        package_docu.main_parser("qcpAPI", ["qcp_objects"])
    assert exc.value.code == 2


def test_embedded_exporter_accepts_explicit_argv_and_command(recipe, capsys):
    with pytest.raises(SystemExit) as exc:
        package_docu.main_parser("example", ["qcp_objects"], argv=["--help"], command="example export")
    assert exc.value.code == 0
    assert "example export --in-place -f" in capsys.readouterr().out

    package_docu.main_parser(
        "example", ["qcp_objects"], argv=["--in-place", "-f", str(recipe)], command="example export"
    )
    assert PIN in recipe.read_text()


def test_exporter_keeps_long_git_pin_and_comment_on_one_line(recipe, monkeypatch):
    long_hash = "a" * 40
    monkeypatch.setattr(package_docu, "load_version", lambda name: f"0.2.1.dev18+g{long_hash}")
    package_docu.main("example", ["qcp_objects"], str(recipe), test=False, in_place=True)
    assert f"'{REPO}@{long_hash}' # project pin" in recipe.read_text()
