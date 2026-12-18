"""Exercise recipe comparison without contacting package indexes."""

import json
import io
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from qcp_global_utils import git_hooks


def test_recipe_checks_installed_records(tmp_path, monkeypatch):
    # Provide Conda records and pip metadata from both VCS and local wheel installs.
    prefix = tmp_path / "analysis"
    records = prefix / "conda-meta"
    records.mkdir(parents=True)
    (records / "numpy.json").write_text(json.dumps({"name": "numpy", "version": "1.26.4"}))
    distributions = {
        "project": SimpleNamespace(version="1.0"),
        "renamed": SimpleNamespace(
            version="1.0", read_text=lambda _: '{"vcs_info":{"vcs":"git","commit_id":"abcdef123fff"}}'
        ),
        "released": SimpleNamespace(version="1.0.0", read_text=lambda _: None),
        "dirty": SimpleNamespace(version="1.0+gaabbccdde.d20261215", read_text=lambda _: None),
    }
    monkeypatch.setattr(git_hooks.metadata, "distribution", distributions.__getitem__)
    monkeypatch.setitem(sys.modules, "released._version", SimpleNamespace(__commit_id__="gdeadbeef0"))
    recipe = """name: analysis
dependencies:
  - numpy=1.26
  - python=3.11
  - pip:
    - ..
    - git+ssh://git@example.test/remote.git@abcdef123
    - git+ssh://git@example.test/released.git@deadbeef0
    - git+ssh://git@example.test/dirty.git@aabbccdde
"""

    # Accept the abbreviated VCS revision and report both independent mismatches.
    issues = git_hooks.check_recipe(
        recipe, "test", prefix, git_hooks.installed_conda_packages(prefix),
        "project", {"remote": "renamed"},
    )
    assert issues == [
        "test: python=3.11 is missing from Conda",
        "test: dirty is a dirty build (1.0+gaabbccdde.d20261215), expected aabbccdde",
    ]


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "--quiet", tmp_path], check=True)
    monkeypatch.chdir(tmp_path)
    recipe = Path("install/project_env.yaml")
    recipe.parent.mkdir()
    recipe.write_text("name: project-env\ndependencies: []\n")
    git_hooks.git("add", "--", recipe)
    return recipe


@pytest.mark.parametrize("version", ["0.2.1.dev18+gd538672fe", "0.2.1"])
def test_pre_commit_stages_only_the_refreshed_recipe(checkout, monkeypatch, version):
    monkeypatch.setenv("CONDA_PREFIX", sys.prefix)
    monkeypatch.setenv("CONDA_DEFAULT_ENV", "project-env")
    monkeypatch.delitem(sys.modules, "hook_test_module", raising=False)
    source = Path("src")
    source.mkdir()
    (source / "hook_test_module.py").write_text("VALUE = 1\n")
    (source / "notes.txt").write_text("leave untracked\n")
    checkout.chmod(0o640)
    old = checkout.read_text()
    new = old.replace("[]", "[numpy]")
    script = (
        "from pathlib import Path\n"
        "import sys\n"
        f"Path(sys.argv[-1]).write_text({new!r})\n"
    )
    monkeypatch.setattr(git_hooks, "load_version", lambda package: version)
    if version == "0.2.1":
        monkeypatch.setitem(sys.modules, "dependency._version", SimpleNamespace(__commit_id__="gd538672fe"))
    monkeypatch.setattr(sys, "argv", ["hook", "pre-commit"])
    # A real temporary Git checkout and exporter exercise argument passing and staging.
    git_hooks.run_hook(checkout, [sys.executable, "-c", script], ["dependency"], "project")

    assert checkout.read_text() == new
    assert checkout.stat().st_mode & 0o777 == 0o640
    assert git_hooks.git("show", f":{checkout}") == new.rstrip()
    assert git_hooks.git("diff", "--cached", "--name-only") == str(checkout)
    assert list(checkout.parent.iterdir()) == [checkout]


@pytest.mark.parametrize(("version", "message"), [
    ("0.2.1.dev18+gd538672fe.d20261215", "dirty dependencies: dependency"),
    ("0.2.1", "no recorded Git revision: dependency"),
])
def test_refresh_rejects_unpinnable_dependencies(checkout, monkeypatch, version, message):
    monkeypatch.setattr(git_hooks, "load_version", lambda package: version)
    monkeypatch.delitem(sys.modules, "dependency._version", raising=False)
    with pytest.raises(SystemExit, match=message):
        git_hooks.refresh_pins(checkout, ["exporter-must-not-run"], ["dependency"])
    assert git_hooks.git("diff", "--name-only") == ""


def test_refresh_rejects_unstaged_recipe(checkout):
    checkout.write_text(checkout.read_text() + "# an unstaged edit\n")
    with pytest.raises(SystemExit, match="unstaged changes"):
        git_hooks.refresh_pins(checkout, ["exporter-must-not-run"], ["dependency"])
    assert git_hooks.git("diff", "--name-only") == str(checkout)


def test_refresh_does_not_replace_an_up_to_date_recipe(checkout, monkeypatch):
    monkeypatch.setattr(git_hooks, "load_version", lambda package: "0.2.1.dev18+gd538672fe")
    original = checkout.stat()

    git_hooks.refresh_pins(checkout, [sys.executable, "-c", "pass"], ["dependency"])

    assert checkout.stat().st_ino == original.st_ino
    assert git_hooks.git("diff", "--name-only") == ""


def test_pre_push_reads_the_proposed_commit_recipe(checkout, tmp_path, monkeypatch):
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.test",
         "-c", "core.hooksPath=/dev/null", "commit", "--quiet", "-m", "Add recipe"],
        check=True,
    )
    revision = git_hooks.git("rev-parse", "HEAD")
    prefix = tmp_path / "project-env"
    prefix.mkdir()
    checkout.write_text(checkout.read_text().replace("project-env", "wrong-env"))
    monkeypatch.setattr(sys, "prefix", str(prefix))
    monkeypatch.setattr(
        sys, "stdin", io.StringIO(f"refs/heads/main {revision} refs/heads/main {'0' * len(revision)}\n")
    )

    tested = []
    monkeypatch.setattr(git_hooks, "_test_push", lambda recipe, commits, command: tested.append((commits, command)))
    git_hooks.pre_push(checkout, ["origin", "remote"], "project")
    assert tested == [([revision], ("python", "-B", "-I", "-m", "pytest"))]
    with pytest.raises(SystemExit, match="recipe declares wrong-env"):
        git_hooks.pre_push(checkout, [], "project")


@pytest.mark.parametrize("active", [None, "another-env", "expected-env"])
def test_pre_commit_requires_active_environment(tmp_path, monkeypatch, active):
    from qcp_global_utils.pre_commit import check_conda_imports

    # Use a recipe whose declared environment differs from its filename.
    install = tmp_path / "install"
    install.mkdir()
    (install / "project_env.yml").write_text("name: expected-env\n")
    source = tmp_path / "src"
    source.mkdir()
    (source / "example_for_hook.py").write_text("value = 1\n")

    # Keep the interpreter fixed while varying Conda activation.
    prefix = tmp_path / "expected-env"
    monkeypatch.setattr(sys, "prefix", str(prefix))
    monkeypatch.delenv("CONDA_DEFAULT_ENV", raising=False)
    if active is None:
        monkeypatch.delenv("CONDA_PREFIX", raising=False)
    else:
        monkeypatch.setenv("CONDA_PREFIX", str(tmp_path / active))
    if active == "expected-env":
        assert check_conda_imports(tmp_path)
    else:
        with pytest.raises(SystemExit, match="conda activate expected-env"):
            check_conda_imports(tmp_path)


def test_checkout_hook_explains_missing_shared_package(monkeypatch):
    from qcp_global_utils.pre_commit import checkout_git_hook

    monkeypatch.setitem(sys.modules, "qcp_global_utils", None)
    with pytest.raises(ImportError, match="Activate the repository's Conda environment") as caught:
        checkout_git_hook()
    assert isinstance(caught.value.__cause__, ModuleNotFoundError)


@pytest.mark.parametrize("mode", ["manual", "push", "delete"])
def test_fresh_pre_push_uses_committed_checkout(checkout, tmp_path, monkeypatch, mode):
    raw_run = subprocess.run
    raw_output = subprocess.check_output
    identities = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.test"]
    for name in ("project-env", "renamed-env"):
        checkout.write_text(f"name: {name}\ndependencies:\n  - pip:\n    - ..\n")
        git_hooks.git("add", "--", checkout)
        raw_run([*identities, "-c", "core.hooksPath=/dev/null", "commit", "-qm", name], check=True)
    old, head = [git_hooks.git("rev-parse", ref) for ref in ("HEAD^", "HEAD")]
    checkout.write_text("name: dirty-working-tree\n")

    conda = str(tmp_path / "mock-conda")
    monkeypatch.setenv("CONDA_EXE", conda)
    monkeypatch.setenv("PYTHONPATH", "/must-not-leak")
    monkeypatch.setenv("PYTEST_ADDOPTS", "--must-not-leak")
    monkeypatch.setattr(git_hooks, "gettempdir", lambda: str(tmp_path))
    command = ("python", "-B", "-I", "-m", "pytest", "tests")
    calls = []
    clones = []

    def check_output(argv, **kwargs):
        if argv[0] != conda:
            return raw_output(argv, **kwargs)
        assert argv[1:] == ["env", "list", "--json"]
        calls.append(("list", None))
        return json.dumps({"envs": ["/envs/test_project-env", "/envs/test_renamed-env"]})

    def run(argv, **kwargs):
        if argv[0] != conda:
            return raw_run(argv, **kwargs)
        assert kwargs["check"]
        assert {"PYTHONPATH", "PYTEST_ADDOPTS", "GIT_DIR"}.isdisjoint(kwargs["env"])
        name = argv[argv.index("--name") + 1]
        if argv[1:3] == ["env", "remove"]:
            calls.append(("remove", name))
        elif argv[1:3] == ["env", "create"]:
            committed_recipe = argv[argv.index("--file") + 1]
            assert committed_recipe.parent == kwargs["cwd"]
            assert committed_recipe.read_text().startswith(f"name: {name.removeprefix('test_')}\n")
            assert "- .." in committed_recipe.read_text()
            clones.append(committed_recipe.parent.parent)
            calls.append(("create", name))
        else:
            assert argv[1:] == ["run", "--no-capture-output", "--name", name, *command]
            assert kwargs["cwd"] == clones[-1]
            revision = raw_output(["git", "rev-parse", "HEAD"], cwd=kwargs["cwd"], env=kwargs["env"], text=True).strip()
            assert revision == {"test_project-env": old, "test_renamed-env": head}[name]
            calls.append(("run", name))

    monkeypatch.setattr(subprocess, "check_output", check_output)
    monkeypatch.setattr(subprocess, "run", run)
    delete = f"delete {'0' * len(head)} remote {head}\n"
    updates = delete + "".join(f"src {oid} dst {head}\n" for oid in (old, head, old)) if mode == "push" else delete
    monkeypatch.setattr(sys, "stdin", io.StringIO(updates))
    monkeypatch.setattr(sys, "argv", ["hooks", "pre-push", *([] if mode == "manual" else ["origin", "remote"])])
    git_hooks.run_hook(checkout, (), (), "project", pre_push_test=command)

    names = {old: "test_project-env", head: "test_renamed-env"}
    revisions = {"manual": [head], "push": sorted([old, head]), "delete": []}[mode]
    assert calls == [call for oid in revisions
                     for call in [("list", None), ("remove", names[oid]), ("create", names[oid]), ("run", names[oid])]]
    assert all(not clone.exists() for clone in clones)
    assert checkout.read_text() == "name: dirty-working-tree\n"
