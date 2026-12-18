"""Reusable local Git hook checks for projects with a Conda environment recipe."""

from importlib import metadata
import json
import os
from pathlib import Path
import re
from stat import S_IMODE
import subprocess
import sys
from tempfile import TemporaryDirectory, gettempdir

from packaging.requirements import InvalidRequirement, Requirement
from packaging.version import InvalidVersion, Version
from ruamel.yaml import YAML

from qcp_global_utils.convenience.chdir import chdir
from qcp_versioning.helper import installed_commit_id
from qcp_versioning.package_docu import _SELF_INSTALL, load_version

from .pre_commit import check_imports, require_active_conda_env


def git(*args, **kwargs):
    return subprocess.check_output(["git", *map(str, args)], text=True, **kwargs).strip()


_GIT_REVISION = re.compile(r"[0-9a-fA-F]{7,64}")


def _scm_build(reported):
    """Return the revision and dirty flag from a setuptools-scm local label."""
    try:
        local = Version(reported).local or ""
    except InvalidVersion:
        return None, False
    revision, _, suffix = local.partition(".")
    dirty = bool(re.search(r"(?:^|\.)d[0-9]{8}$", local))
    if revision.startswith("g") and _GIT_REVISION.fullmatch(revision[1:]) and (not suffix or dirty):
        return revision[1:], dirty
    return None, dirty


def refresh_pins(recipe, exporter, packages):
    """Refresh and stage a recipe with a project's exporter when its builds are clean."""
    # Avoid staging unrelated edits or exporting revisions from dirty dependency builds.
    git("ls-files", "--error-unmatch", "--", recipe)
    if git("diff", "--name-only", "--", recipe):
        raise SystemExit(f"Stage or stash the unstaged changes to {recipe} before committing.")
    versions = {package: load_version(package) for package in packages}
    builds = {package: _scm_build(version) for package, version in versions.items()}
    dirty = [package for package, (_, is_dirty) in builds.items() if is_dirty]
    if dirty:
        raise SystemExit(
            f"Cannot refresh Conda pins for dirty dependencies: {', '.join(dirty)}. "
            "Commit or stash their changes, reinstall clean builds, and retry."
        )
    missing = [
        package for package, (revision, _) in builds.items()
        if revision is None and installed_commit_id(package, versions[package]) is None
    ]
    if missing:
        raise SystemExit(
            f"Cannot refresh Conda pins because these dependencies have no recorded Git revision: "
            f"{', '.join(missing)}. Reinstall them from clean Git builds and retry."
        )
    if not builds:
        return

    # Use the project's exporter on a copy and stage only its recipe update.
    original = recipe.read_bytes()
    with TemporaryDirectory(prefix=".qcp-pins-", dir=recipe.parent) as work:
        candidate = Path(work) / recipe.name
        candidate.write_bytes(original)
        subprocess.run([*exporter, "--in-place", "-f", candidate], check=True)
        if candidate.read_bytes() == original:
            return
        if recipe.read_bytes() != original or git("diff", "--name-only", "--", recipe):
            raise SystemExit(f"{recipe} changed during pin refresh. Review it and retry the commit.")
        candidate.chmod(S_IMODE(recipe.stat().st_mode))
        candidate.replace(recipe)
        git("add", "--", recipe)
        print(f"Staged refreshed dependency pins in {recipe}.")


def pre_commit(recipe, exporter, packages, *, source="src"):
    """Check staged whitespace and imports before refreshing a project's recipe."""
    # Require activation before checking or refreshing anything in the checkout.
    require_active_conda_env(recipe)

    # Check the checkout before changing the dependency recipe.
    subprocess.run(["git", "diff", "--cached", "--check"], check=True)
    if not check_imports(Path(source)):
        raise SystemExit(1)
    refresh_pins(recipe, exporter, packages)


def installed_conda_packages(prefix):
    # Read Conda's installation records without solving or contacting a channel.
    records = (prefix / "conda-meta").glob("*.json")
    return {record["name"]: record["version"]
            for record in (json.loads(path.read_text()) for path in records)}


def conda_issue(spec, installed):
    # Single equals pins a version prefix. Double equals requires an exact version.
    match = re.fullmatch(r"([\w-]+)(?:(==?)([\w.+-]+))?", spec)
    if not match:
        return f"unsupported Conda dependency spec: {spec}"
    name, operator, version = match.groups()
    actual = installed.get(name)
    if actual is None:
        return f"{spec} is missing from Conda"
    if operator and actual != version and (operator == "==" or not actual.startswith(version + ".")):
        return f"{spec} requires {version}, installed {actual}"


def git_dependency_issue(spec, git_distributions, distribution=None):
    # Prefer pip's recorded commit, then look for setuptools-scm build metadata.
    remote, sep, expected = spec[4:].split("#", 1)[0].rpartition("@")
    if not sep or not _GIT_REVISION.fullmatch(expected):
        return f"expected a Git commit hash in {spec}"
    repository = remote.rsplit("/", 1)[-1].removesuffix(".git")
    package = distribution or git_distributions.get(repository, repository)
    try:
        dist = metadata.distribution(package)
    except metadata.PackageNotFoundError:
        return f"{package} is missing from pip"
    source = json.loads(dist.read_text("direct_url.json") or "{}")
    vcs = source.get("vcs_info", {})
    if vcs.get("vcs") == "git":
        actual = vcs.get("commit_id")
    else:
        actual, dirty = _scm_build(dist.version)
        if dirty:
            return f"{package} is a dirty build ({dist.version}), expected {expected}"
        if actual is None:
            actual = installed_commit_id(package.replace("-", "_"), dist.version)
    if not isinstance(actual, str) or not _GIT_REVISION.fullmatch(actual):
        return f"{package} has no recorded Git revision, expected {expected}"
    expected, actual = expected.lower(), actual.lower()
    if not (actual.startswith(expected) or expected.startswith(actual)):
        return f"{package} is at {actual}, expected {expected}"


def pip_issue(spec, project_distribution, git_distributions):
    # The recipe installs this project from its checkout and pins its dependencies.
    if spec.startswith("git+"):
        return git_dependency_issue(spec, git_distributions)
    try:
        requirement = Requirement(project_distribution if _SELF_INSTALL.fullmatch(spec) else spec)
    except InvalidRequirement:
        return f"unsupported pip dependency spec: {spec}"
    if requirement.marker and not requirement.marker.evaluate():
        return
    if requirement.url and requirement.url.startswith("git+"):
        return git_dependency_issue(requirement.url, git_distributions, distribution=requirement.name)
    try:
        version = metadata.version(requirement.name)
    except metadata.PackageNotFoundError:
        return f"{spec} is missing from pip"
    if requirement.specifier and not requirement.specifier.contains(version, prereleases=True):
        return f"{spec} does not match installed {version}"


def check_recipe(recipe, label, prefix, installed, project_distribution, git_distributions):
    # Validate all declared entries and report every mismatch together.
    print(f"[LOC] Compare {label} with {prefix}", flush=True)
    document = YAML(typ="safe").load(recipe)
    issues = []
    if document["name"] != prefix.name:
        issues.append(f"recipe declares {document['name']}, running in {prefix.name}")
    for entry in document["dependencies"]:
        if isinstance(entry, str):
            issues.append(conda_issue(entry, installed))
        elif isinstance(entry, dict) and set(entry) == {"pip"}:
            issues.extend(pip_issue(spec, project_distribution, git_distributions) for spec in entry["pip"])
        else:
            issues.append(f"unsupported dependency entry: {entry}")
    return [f"{label}: {issue}" for issue in issues if issue]


def _pushed_commits():
    commits = set()
    for update in sys.stdin:
        if update.strip():
            _, oid, _, _ = update.split()
            if oid.strip("0"):
                commits.add(git("rev-parse", "--verify", f"{oid}^{{commit}}"))
    return sorted(commits)


def _test_push(recipe, commits, command):
    """Run a test command in a fresh Conda environment for each proposed commit."""
    from fcntl import LOCK_EX, flock

    if isinstance(command, (str, bytes)) or not command:
        raise ValueError("pre_push_test must be a nonempty sequence of command arguments")
    if not commits:
        return

    root = Path.cwd()
    if recipe.is_absolute():
        recipe = recipe.relative_to(root)
    if ".." in recipe.parts:
        raise ValueError("The Conda recipe must be inside the project checkout")
    conda = os.environ.get("CONDA_EXE") or "conda"
    env = os.environ.copy()
    for name in (*git("rev-parse", "--local-env-vars").split(),
                 "PYTHONHOME", "PYTHONPATH", "PYTEST_ADDOPTS", "PYTEST_PLUGINS"):
        env.pop(name, None)

    # Serialize refreshes so concurrent hooks cannot remove a test environment in use.
    lock_path = Path(gettempdir()) / f"qcp-{os.getuid()}-pre-push-conda.lock"
    with lock_path.open("a") as lock:
        flock(lock, LOCK_EX)
        for commit in commits:
            with TemporaryDirectory(prefix="qcp-pre-push-") as directory:
                checkout = Path(directory) / "checkout"
                git("clone", "--quiet", "--shared", "--no-checkout", root, checkout, env=env)
                git("-C", checkout, "switch", "--quiet", "--detach", commit, env=env)
                committed_recipe = checkout / recipe
                if not committed_recipe.is_file():
                    raise FileNotFoundError(f"{commit[:12]} has no Conda recipe at {recipe}")
                document = YAML(typ="safe").load(committed_recipe)
                recipe_name = document.get("name") if isinstance(document, dict) else None
                if not isinstance(recipe_name, str) or not recipe_name.strip():
                    raise ValueError(f"{commit[:12]}:{recipe} must declare a Conda environment name")
                test_name = f"test_{recipe_name}"

                print(f"Test {commit[:12]} in a fresh {test_name} environment.", flush=True)
                installed = json.loads(subprocess.check_output([conda, "env", "list", "--json"], env=env))
                if any(Path(prefix).name == test_name for prefix in installed["envs"]):
                    subprocess.run([conda, "env", "remove", "--name", test_name, "--yes"], env=env, check=True)
                # Pip paths such as '..' in the recipe are relative to this directory.
                subprocess.run([conda, "env", "create", "--name", test_name, "--file", committed_recipe, "--yes"],
                               cwd=committed_recipe.parent, env=env, check=True)
                subprocess.run([conda, "run", "--no-capture-output", "--name", test_name, *command],
                               cwd=checkout, env=env, check=True)


def pre_push(recipe, hook_args, project_distribution, *, git_distributions=None, pre_push_test=True):
    """Check proposed committed recipes against the environment running this hook."""
    # Git supplies proposed refs on stdin once. Share the resolved commits across checks.
    commits = _pushed_commits() if hook_args else None
    if pre_push_test is not None and commits is None:
        commits = [git("rev-parse", "--verify", "HEAD^{commit}")]

    # An explicit test command retains the existing custom-command workflow.
    if pre_push_test is not True and pre_push_test is not None:
        _test_push(recipe, commits, pre_push_test)
        return
    git_distributions = git_distributions or {}

    # A Git push checks the committed recipes, while a manual run checks the working file.
    if hook_args:
        recipes = {f"{commit[:12]}:{recipe}": git("show", f"{commit}:{recipe}") for commit in commits}
    else:
        recipes = {str(recipe): recipe.read_text()}

    # Read the local environment once and stop the push if any recipe disagrees.
    if not recipes:
        return
    prefix = Path(sys.prefix)
    installed = installed_conda_packages(prefix)
    issues = [issue for label, text in recipes.items()
              for issue in check_recipe(text, label, prefix, installed, project_distribution, git_distributions)]
    if issues:
        raise SystemExit("Conda environment does not match the recipe:\n  " + "\n  ".join(issues))
    print("Conda environment matches the recipe.")

    # Discover this repository's tests using the interpreter in its fresh test environment.
    if pre_push_test is True:
        _test_push(recipe, commits, ("python", "-B", "-I", "-m", "pytest"))


def run_hook(recipe, exporter, packages, project_distribution, *,
             git_distributions=None, source="src", pre_push_test=True):
    """Dispatch Git hooks. Run pytest by default, pass argv for a custom test, or None for recipe checks only."""
    # Run both commands from the repository root.
    if len(sys.argv) < 2:
        raise SystemExit("Expected pre-commit or pre-push.")
    hook, *arguments = sys.argv[1:]
    try:
        with chdir(git("rev-parse", "--show-toplevel")):
            recipe = Path(recipe)
            if hook == "pre-commit" and not arguments:
                pre_commit(recipe, exporter, packages, source=source)
            elif hook == "pre-push":
                pre_push(recipe, arguments, project_distribution, git_distributions=git_distributions,
                         pre_push_test=pre_push_test)
            else:
                raise SystemExit(f"Unknown hook invocation: {hook} {' '.join(arguments)}")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from None
