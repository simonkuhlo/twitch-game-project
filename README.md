# Twitch game project

Viewers play a game on stream through Twitch channel points and chat; OBS scenes decide which
game scenario is active. Roadmap and status: [GitHub Project](https://github.com/users/simonkuhlo/projects/7) and its
[goals](https://github.com/simonkuhlo/twitch-game-project/issues?q=is%3Aopen+label%3Agoal); why it is built this
way: [docs/decisions.md](docs/decisions.md).

**Documentation:** [docs/README.md](docs/README.md): getting started, configuration, overlay, features, architecture.

## Development

Requires Python 3.14 and [uv](https://docs.astral.sh/uv/). If `uv` isn't on your PATH,
`python -m uv` works the same way.

```powershell
uv sync                 # create .venv and install all workspace packages + dev tools
uv run playwright install chromium  # once: the browser for the browser tests
uv run pytest -n auto   # tests, in parallel
uv run ruff check .     # lint
uv run ruff format .    # format
uv run pyright          # strict type checking
uv run lint-imports     # architecture rules: who may import whom

uv run tgame check      # validate config/, list features and actions
uv run tgame            # start the manager UI, which runs everything, until Ctrl+C
uv run tgame dev        # the same + a console to trigger actions by hand
```

On Windows, `scripts\run.cmd`, `dev.cmd` and `check.cmd` do the same with a double-click
([Shortcuts](docs/guide/cli.md#shortcuts-windows)).

The manager UI runs at http://127.0.0.1:8091/: services, live events and settings. On the first
start it opens the [guided setup](docs/guide/manager.md#guided-setup) for OBS, the overlay and Twitch.
The overlay runs at http://127.0.0.1:8090/ (add `?debug` for a visible background).
Use that URL as a Browser Source in OBS.

## Layout

- `packages/contracts` (`tg_contracts`): messages shared by everything
- `packages/runtime` (`tg_runtime`): bus, service lifecycle, settings, feature API
- `services/`: game host, overlay, OBS gateway, Twitch gateway, manager
- `features/`: one self-contained package per feature (currently `cards`, the card game)
- `scripts/`: double-click shortcuts for Windows
- `config/`: the configuration you edit; `assets/`: overrides for feature assets
