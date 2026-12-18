# Twitch game project

Viewers play a game on stream through Twitch channel points and chat; OBS scenes decide which
game scenario is active. See [docs/mvp-plan.md](docs/mvp-plan.md) for architecture, decisions
and milestones.

**Documentation:** [docs/README.md](docs/README.md): getting started, configuration, overlay, features, architecture.

## Development

Requires Python 3.14 and [uv](https://docs.astral.sh/uv/). If `uv` isn't on your PATH,
`python -m uv` works the same way.

```powershell
uv sync                 # create .venv and install all workspace packages + dev tools
uv run pytest           # tests
uv run ruff check .     # lint
uv run ruff format .    # format
uv run pyright          # strict type checking

uv run tgame check      # validate config/, list features and actions
uv run tgame dev        # run everything + a console to trigger actions by hand
uv run tgame run        # run everything until Ctrl+C
```

The overlay runs at http://127.0.0.1:8090/ (add `?debug` for a visible background).
Use that URL as a Browser Source in OBS.

## Layout

- `packages/contracts` (`tg_contracts`): messages shared by everything
- `packages/runtime` (`tg_runtime`): bus, service lifecycle, settings, feature API
- `services/`: game host, overlay, manager (later: OBS and Twitch gateways)
- `features/`: one self-contained package per feature (currently `looter`)
- `config/`: the configuration you edit; `assets/`: overrides for feature assets
