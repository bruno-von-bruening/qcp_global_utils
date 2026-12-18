# Preamble

Utilities of the qcp (Quant-Chem-Properties).
Very generic routines for running shell commands, spanning parallel workers, etc. ...

# Setting up
## install
Installation through ```qcp_installer``` package (sibling of current package)
Check ```install/INSTALL.md``` for details.

## Code version provenance

`Code_Version` holds the executable name and the producer's identifier verbatim.
The ORM's `Code.to_object()` can construct it directly from the two stored fields.

```python
from qcp_global_utils.code_version import Code_Version

# In qcp_orm.tables.meta.Code
def to_object(self) -> Code_Version:
    return Code_Version(code=self.code, reported_version=self.reported_version)
```

| `reported_version` | `version` | `local_label` |
| --- | --- | --- |
| `0.2.1` | `0.2.1` | `None` |
| `0.2.1.dev18+gd538672fe` | `0.2.1.dev18` | `gd538672fe` |
| `0.2.1.dev18+gd538672fe.d20261203` | `0.2.1.dev18` | `gd538672fe.d20261203` |
| `v0.2.1+Site-Build` | `0.2.1` | `site.build` |
| `gd538672fe` | `None` | `None` |
| `sha256-<digest>` | `None` | `None` |

The model uses composition because a historical commit or script digest can
identify a build without supplying a package version. Its optional
`package_version` property exposes a `packaging.version.Version` when PEP 440
parsing succeeds. The legacy `qcp_versioning.helper.Version` requires numeric
release components and parses the narrower setuptools-scm Git format for its
existing callers.

`model_dump()` returns `code` and `reported_version`. Use those values for exact
provenance checks. The normalized views are available as Python properties.


## Pre-push tests

Enable the repository hook with `git config core.hooksPath .githooks` after installing
the project's Conda recipe. The shared pre-push hook validates the local recipe,
builds a fresh `test_<recipe name>` environment for each distinct commit being
pushed, and runs `python -B -I -m pytest` from that commit's checkout. Its pytest
configuration controls discovery. A failing build or test blocks the push.

Repositories using `qcp_global_utils.git_hooks.run_hook` get this behavior by
default. Include pytest and the project installation in the Conda recipe.
Pass a command sequence as `pre_push_test` to customize the test invocation, or
pass `None` for recipe checks alone.
