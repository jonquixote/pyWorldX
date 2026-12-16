# Local pinned-stack dev environment (Python 3.12 + Poetry)

Verified working on this server on 2026-12-15 (plan item 1, option 1).
The system interpreter is Python 3.14 and cannot use the Poetry lockfile
(numpy 1.26.4 has no cp314 wheels); this setup provides a disposable
user-local Python 3.12 + Poetry environment mirroring CI's 3.12 leg.
Nothing here is committed — all venvs live outside the repo under
`~/.venvs`, so no `.gitignore` entries are needed. Delete `~/.venvs`
(and `~/.local/share/uv`) to remove all of it.

## Exact versions used

| Tool | Version | Location |
|---|---|---|
| uv | 0.13.16 (x86_64-unknown-linux-gnu) | `~/.local/bin/uv` |
| Python | 3.12.16 (cpython-3.12.16-linux-x86_64-gnu) | uv-managed, `~/.local/share/uv/python/...` |
| Poetry | 2.5.3 | `~/.venvs/poetry312` (tooling venv) |
| Project venv | from `poetry.lock` (59 packages installed) | `~/.venvs/poetry-venvs/pyworldx-<hash>-py3.12` |
| mypy (pinned) | 1.20.0 | project venv |
| ruff (pinned) | 0.3.7 | project venv |
| pytest (pinned) | 8.4.2 | project venv |

The uv installer was fetched from `https://astral.sh/uv/install.sh`.
Pin/verify the uv version before reuse (the installer itself is
unpinned upstream; record the version it installs, as above).

## Setup commands

```bash
# 1. uv (user-local, no sudo)
curl --proto '=https' --tlsv1.2 -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"          # uv 0.13.16

# 2. Python 3.12 via uv
uv python install 3.12                        # 3.12.16

# 3. Poetry tooling venv (kept separate from the project venv)
uv venv ~/.venvs/poetry312 --python 3.12
uv pip install --python ~/.venvs/poetry312/bin/python poetry   # 2.5.3

# 4. Project environment from the lock file (venvs NOT in /tmp, NOT in repo)
export POETRY_VIRTUALENVS_PATH="$HOME/.venvs/poetry-venvs"
export POETRY_VIRTUALENVS_IN_PROJECT=false
cd <repo checkout>
~/.venvs/poetry312/bin/poetry check --lock    # exit 0 (deprecation warnings only)
~/.venvs/poetry312/bin/poetry env use ~/.venvs/poetry312/bin/python
~/.venvs/poetry312/bin/poetry install --extras pipeline   # 59 installs, 0 updates
```

`poetry check --lock` passes: `pyproject.toml` and `poetry.lock` are in
sync (Poetry 2.5.3 emits deprecation warnings for `[tool.poetry]`
fields, but no lock errors).

## Gotcha: in-project `.venv` hijacks `poetry run`

If the checkout root contains a `.venv` (e.g. a symlink to another
venv, as agent worktrees may create), `poetry run ...` silently uses
that interpreter instead of the Poetry-managed one (observed: local
ruff 0.17.7 instead of pinned 0.3.7). Either remove the in-project
`.venv`, or invoke the project venv's binaries directly:

```bash
PY=~/.venvs/poetry-venvs/pyworldx-*/bin/python   # or: poetry env info -p
PYTHONPATH=$PWD $PY -m mypy data_pipeline/ --ignore-missing-imports
PYTHONPATH=$PWD $PY -m ruff check data_pipeline/
PYTHONPATH=$PWD $PY -m pytest data_pipeline/tests/ -q
```

## Verification evidence (2026-12-15, this setup)

- `mypy data_pipeline/` (project config): clean, pinned 1.20.0
  and local 2.4.1. `mypy pyworldx/`: clean under pinned 1.20.0.
- `ruff check data_pipeline/` (pinned 0.3.7, CI default rules): clean.
- `pytest data_pipeline/tests/`: **437 passed, 20 deselected** at the
  mypy-branch stage (integrated counts have since grown) under
  Python 3.12.16 / pinned deps (numpy 1.26.4, pandas 2.3.3).

## Residual gaps

- Only the 3.12 CI leg is reproduced locally; Python 3.11 is not
  installed (`uv python install 3.11` if the 3.11 leg is wanted).
  The lockfile targets `python = "^3.11"`, which admits 3.12.
- The system Python 3.14 venv (`/srv/agent-work/pyWorldX/.venv`) is
  unchanged and still used for quick local runs; it is NOT the pinned
  stack (newer numpy/pandas/mypy/ruff), so mypy/ruff results there can
  differ — CI/pinned results are authoritative when they disagree.
