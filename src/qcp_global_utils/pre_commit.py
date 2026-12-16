"""Run a checkout's source-module imports using its declared Conda environment."""

import argparse
import importlib
import os
from pathlib import Path
import shlex
import sys


def find_conda_recipe(root):
    """Find the repository's canonical install/*_env.yaml or .yml recipe."""
    recipes = sorted(p for p in (Path(root) / "install").glob("*_env.y*ml")
                     if p.suffix in (".yaml", ".yml") and not p.name.startswith("test_"))
    if len(recipes) != 1:
        raise ValueError(f"Expected one Conda recipe in {root}/install, found {recipes}. Pass --recipe.")
    return recipes[0]


def check_imports(source):
    """Import modules from a source directory and report each failed import."""
    source = Path(source).resolve(strict=True)
    sys.path.insert(0, str(source))
    failed = 0
    checked = 0
    try:
        # Discover modules without importing parent packages during enumeration.
        for path in sorted(source.rglob("*.py")):
            parts = path.relative_to(source).with_suffix("").parts
            if parts[-1] == "__init__":
                parts = parts[:-1]
            if not parts or not all(part.isidentifier() for part in parts):
                continue
            name = ".".join(parts)
            checked += 1
            try:
                module = importlib.import_module(name)
                if Path(module.__file__).resolve() != path.resolve():
                    raise ImportError(f"resolved to {module.__file__} instead of {path}")
            except (Exception, SystemExit) as error:
                print(f"{name}: {type(error).__name__}: {error}", file=sys.stderr)
                failed += 1
    finally:
        sys.path.remove(str(source))
    print(f"Checked {checked} source modules with {sys.executable}. Failures: {failed}.")
    return checked > 0 and failed == 0


def require_active_conda_env(recipe):
    """Require the recipe's environment and its own Python interpreter."""
    from ruamel.yaml import YAML

    # Compare the activated prefix as well as the environment name (including path activation).
    name = YAML(typ="safe").load(Path(recipe))["name"]
    prefix = os.environ.get("CONDA_PREFIX")
    active = os.environ.get("CONDA_DEFAULT_ENV")
    if not prefix or Path(prefix).resolve() != Path(sys.prefix).resolve() or (
        Path(prefix).name != name and active != name
    ):
        raise SystemExit(f"Pre-commit requires the environment declared in {recipe}. "
                         f"Activate it with: conda activate {shlex.quote(name)}")


def check_conda_imports(root=".", *, recipe=None, source="src"):
    """Check imports in the active environment declared by the project's recipe."""
    root = Path(root).resolve()
    recipe = root / recipe if recipe else find_conda_recipe(root)

    # Check activation before loading the project's source modules.
    require_active_conda_env(recipe)
    return check_imports(root / source)


def checkout_git_hook():
    """Load the shared hook API when this file is run from a configured checkout."""
    try:
        import qcp_global_utils
    except ImportError as error:
        raise ImportError(
            "Could not import qcp_global_utils. Activate the repository's Conda environment "
            "and retry the Git hook."
        ) from error

    # An older installed package may supply dependencies but lack the shared hook module.
    directory = str(Path(__file__).resolve().parent)
    if directory not in qcp_global_utils.__path__:
        qcp_global_utils.__path__.append(directory)
    from qcp_global_utils.git_hooks import run_hook
    return run_hook


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".")
    parser.add_argument("--recipe")
    parser.add_argument("--source", default="src")
    parser.add_argument("--check-source", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.check_source:
        return int(not check_imports(args.check_source))
    return int(not check_conda_imports(args.root, recipe=args.recipe, source=args.source))


if __name__ == "__main__":
    raise SystemExit(main())
