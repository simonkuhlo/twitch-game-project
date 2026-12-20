# Project guide

Learning project: a Twitch-driven stream game (Python 3.14, uv workspace). Roadmap and status live on GitHub: goals and tasks (issues) on `simonkuhlo/twitch-game-project` and the Project *Tgame roadmap* (see [docs/dev/workflow.md](docs/dev/workflow.md)). Why things are built the way they are: [docs/decisions.md](docs/decisions.md).

## Design rules (non-negotiable)

- **Configuration over code.** Tunable values (names, costs, cooldowns, texts, timings, pools, mappings) belong in typed settings models loaded from `config/*.toml`, never as literals in logic.
- **Presentation is swappable.** Overlay templates, animations, images and sounds are assets referenced by key/path through config. No asset paths or visual details hard-coded in Python.
- **Features are self-contained.** Everything belonging to a feature (actions, handlers, settings model, default config, cue templates, assets, its storage) lives in `features/<name>/`. Adding/removing a feature must not require edits outside that folder and `config/`. If a change seems to need one, extend the generic feature API in `tg_runtime`/`tg_contracts` instead.
- **Infrastructure is feature-agnostic.** `packages/` and `services/` never import or name a specific feature.
- **Dependency direction:** features → `tg_runtime`, `tg_contracts`. Services → `tg_runtime`, `tg_contracts`. Services never import each other or features; features never import each other or services (not even in tests). All communication goes through the bus. Only exception: `tg_manager` is the composition root and imports services (never features; those are discovered via entry points).
- **The admin area stays complete.** Everything a feature stores about a player must be visible and editable in its admin panel (`ctx.admin`, player page `/admin`). Any change that adds player data or a new way to change it extends the feature's admin router, panel, tests and README in the same change. See `docs/dev/writing-features.md#admin-area`.
- **Strict typing everywhere:** pyright strict must pass; prefer Pydantic models, `Protocol`s and PEP 695 generics over untyped dicts. Messages are frozen Pydantic models (`Event` = past tense, `Command` = imperative, one handler).

## Working conventions

- **Documentation is part of every change, forever.** `docs/` describes what the system does *today*. Any change to behaviour, configuration, commands, messages or features updates the matching page in the same commit/PR: user guide in `docs/guide/`, developer docs in `docs/dev/`, each feature's own `features/<key>/README.md` (actions, every setting, every cue and its template data), and the status table in `docs/README.md`. New features get a README and a row in `docs/README.md`. `services/manager/tests/test_docs.py` enforces part of this (settings fields, features, links); the rest is on us. Plans and status live only on GitHub (issues, goals, the Project), never in `docs/`; a decision made in a change gets a row in `docs/decisions.md` in the same PR.

- Run the system: `uv run tgame check | run | dev` (dev = console to trigger actions; overlay at http://127.0.0.1:8090/?debug).
- Commands: `uv sync`, `uv run pytest`, `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run lint-imports` (`python -m uv` if `uv` is not on PATH). All must pass before committing; CI (GitHub Actions, `.github/workflows/ci.yml`) runs them on every PR on Ubuntu and Windows, and `main` only accepts PRs with green CI ([workflow](docs/dev/workflow.md#continuous-integration)). Browser tests (`@pytest.mark.browser`) need Chromium once: `uv run playwright install chromium` (skipped without it).
- Work is organised as **goals** (issues labelled `goal`, their tasks are sub-issues) and **tasks**; milestones are no longer used. One branch and one PR per goal; the PR body closes the goal and its tasks and contains the walkthrough. Tasks without a goal get their own branch and PR (the PR closes the issue). New issues go on the Project with `Status`, `Horizon`, `Kind` and `Estimate` (points 1, 2, 3, 5, 8) set ([workflow](docs/dev/workflow.md#units-of-work)).
- Housekeeping runs at the end of every goal of 8 points or more, and otherwise after about 5 merged PRs: the `housekeeping` skill, following [docs/housekeeping/](docs/housekeeping/README.md).
- The user wants each goal built fully and then explained, focusing on technologies new to them (Twitch EventSub, obs-websocket, uv, asyncio architecture), not basic Python.
