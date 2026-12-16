$PSI4_EXE does not get processed.
I could just have a process or cycle options that drop the file and then reads in (to process like input is processed through init)

# How does the qcp_export_envo work
Prepare
1. SHould setup version dynamically with setuptool-scm (have a look at e.g. qcp/density_operations)
2.  copy qcp_export_envo.py and add it to source (look again e.g. at qcp/density_operations)
    Define the package name and the custom pip dependencies

Then follow the steps:
1. Just run test/make sure the stuff is running/using right dependencies
2. run qcp_export_envo.py -f <the old envo file> (this will update dependencies)
3. if dirty make a commit and pip install to current envo!
3. vimdiff (v -d ) and adopt the changes!

# For install maintenance
The qcp_export is also installed when installing other pip project (so only works if its the last).
How can I tell which is the main project from which qcp_export_envo should be sourced then?

## smaller test
Do not wipe the conda but just update it (use --test-fast option for that!)

## Conda import checks before committing

A repository with a `src/` layout can call the shared checker from its Git
pre-commit hook. Run the hook from the repository root with a launcher Python
that has this version of `qcp_global_utils` installed.

```python
#!/usr/bin/env python
try:
    from qcp_global_utils.pre_commit import main
except ImportError as error:
    raise ImportError(
        "Could not import the shared pre-commit checker. Activate the repository's "
        "Conda environment and retry the Git hook."
    ) from error

raise SystemExit(main())
```

The checker reads the environment name from the canonical recipe under
`install/` and requires that environment to be active. On a mismatch it exits with the
activation command. With the expected environment active, it imports the
checkout's Python modules and returns a failing exit status on import errors.
Use `--recipe PATH` to select among recipes and `--source PATH` for a different
source layout. Python hooks can import `check_conda_imports` from
`qcp_global_utils.pre_commit` and test its boolean result.
