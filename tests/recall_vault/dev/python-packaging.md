# Python Packaging Notes

New projects use a `src/` layout and a `pyproject.toml` with hatchling as the build backend. uv manages the virtual environment and the lock file: `uv add` for a dependency, `uv sync` to install, `uv run` to run anything inside the environment.

Pin direct dependencies with lower bounds only in `pyproject.toml`; the lock file pins the exact versions. Console scripts go in `[project.scripts]`. For a tool installed for daily use, `uv tool install --editable .` picks up code changes without reinstalling, but a new dependency still needs a reinstall.
